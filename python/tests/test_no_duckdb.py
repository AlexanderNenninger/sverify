"""Without DuckDB (#1288, #1485 item 16): every module imports, `verify`
proves a plan, and what runs on DuckDB names the extra to install."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap


def run(code: str, engine: str | None = None) -> str:
    """`code` in a Python where `import duckdb` fails, with `SVERIFY_ENGINE`
    naming `engine`, or unset: the suite sets it to DuckDB (`_suite.py`)."""
    env = {k: v for k, v in os.environ.items() if k != "SVERIFY_ENGINE"}
    if engine is not None:
        env["SVERIFY_ENGINE"] = engine
    prelude = (
        "import sys, warnings; warnings.simplefilter('ignore'); sys.modules['duckdb'] = None\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", prelude + textwrap.dedent(code)],
        capture_output=True,
        text=True,
        env=env,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout.strip()


def test_a_call_that_names_its_engine_needs_no_default_engine() -> None:
    """`SVERIFY_ENGINE` names an engine that is not installed: a connection on
    another works, and only a call that names none refuses, naming the extra
    (#5003)."""
    out = run(
        """
        import pyarrow as pa, sverify as sv
        con = sv.connect("polars")
        con.put("t", pa.table({"a": [1]}))
        print(con.rows("t"))
        try:
            sv.connect()
        except ImportError as e:
            print(e)
        """,
        engine="duckdb",
    )
    assert out.splitlines() == [
        "[(1,)]",
        "engine 'duckdb' is not installed: pip install 'sverify[duckdb]'",
    ]


#: Whether an `ImportError` is a failure: the module that was missing is sverify's own,
#: DuckDB, or unnamed. A re-raise (`raise ImportError(...) from e`) is judged by its cause.
MISSING = """
        def is_bad(e):
            if e.name is None and isinstance(e.__cause__, ImportError):
                e = e.__cause__
            name = e.name
            return name is None or name.split(".")[0] in ("sverify", "sverify_duckdb", "duckdb")
"""


def test_a_reraised_import_error_is_judged_by_its_cause() -> None:
    out = run(
        MISSING
        + """
        def reraise(cause):
            try:
                raise cause
            except ImportError as e:
                try:
                    raise ImportError("needs the extra") from e
                except ImportError as outer:
                    return is_bad(outer)
        print(reraise(ModuleNotFoundError("x", name="deltalake")),
              reraise(ModuleNotFoundError("x", name="duckdb")),
              reraise(ModuleNotFoundError("x", name="sverify.io")),
              is_bad(ImportError("no name")))
        """
    )
    assert out == "False True True True"


def test_every_module_imports_without_duckdb() -> None:
    out = run(
        MISSING
        + """
        import importlib, pkgutil, sverify, sverify_duckdb
        bad = []
        for pkg in (sverify, sverify_duckdb):
            for m in pkgutil.walk_packages(pkg.__path__, pkg.__name__ + "."):
                if m.name.startswith(("sverify.skills", "sverify.ibis_substrait")):
                    continue
                if "__main__" in m.name:
                    continue
                try:
                    importlib.import_module(m.name)
                except ImportError as e:
                    # Only a package of another extra may be missing: sverify's own
                    # modules, DuckDB and an error without a module name may not.
                    if is_bad(e):
                        bad.append(f"{m.name}: {e}")
        print(bad)
        """
    )
    assert out == "[]"


def test_verify_proves_a_plan_without_duckdb() -> None:
    out = run(
        """
        import ibis, sverify as sv
        from ibis import _
        t = ibis.table({"k": "int64"}, name="t")
        r = sv.verify(t.select(y=t.k + 1), requires={"t": [_.k.between(0, 9)]},
                      ensures=[_.y >= 1], counterexamples=0)
        sql = sv.verify("SELECT k + 1 AS y FROM t", tables={"t": {"k": "int64"}},
                        requires={"t": [_.k.between(0, 9)]}, ensures=["y >= 1"],
                        counterexamples=0)
        print(r.verdict, sql.verdict, "SELECT" in r.to_sql("duckdb").upper(),
              "duckdb" in {m for m, v in sys.modules.items() if v})
        """
    )
    assert out == "proved proved True False"


def test_running_on_duckdb_names_the_extra() -> None:
    out = run(
        """
        import sverify as sv
        try:
            sv.connect("duckdb")
        except ImportError as e:
            print(e)
        """
    )
    assert "sverify[duckdb]" in out


def test_an_engine_that_is_installed_is_not_told_to_install_it() -> None:
    """`connect("spark")` with PySpark present is not the DuckDB message: the
    hint names an extra only where a module of the engine is missing."""
    import pytest

    pytest.importorskip("pyspark")
    out = run(
        """
        import sverify as sv
        try:
            sv.connect("spark")
            print("connected")
        except Exception as e:
            print(type(e).__name__, e)
        """
    )
    # A Spark startup failure (no JVM) may happen; a missing module may not.
    assert "sverify[spark]" not in out
    assert not out.startswith(("EngineMissingError", "ImportError", "ModuleNotFoundError")), out


def test_a_polars_connection_needs_no_duckdb() -> None:
    """`connect("polars")` holds Arrow tables: `put`, `table`, `verify` and `run`
    work with no DuckDB, and an Ibis expression on the connection refuses to
    execute, naming the engine to run on (#1764)."""
    import pytest

    pytest.importorskip("polars")
    out = run(
        """
        import pyarrow as pa, sverify as sv
        from ibis import _
        con = sv.connect("polars")
        con.put("t", pa.table({"k": pa.array([1, 2, 3], pa.int64())}))
        t = con.table("t")
        report = sv.verify(t.select(y=t.k + 1), requires={"t": [_.k.between(0, 9)]},
                           ensures=[_.y >= 1], counterexamples=0)
        rows = report.run(con, "polars").to_pylist()
        try:
            t.execute()
        except NotImplementedError as e:
            refused = "polars" in str(e)
        print(report.verdict, rows, refused, "duckdb" in {m for m, v in sys.modules.items() if v})
        """
    )
    assert out == "proved [{'y': 2}, {'y': 3}, {'y': 4}] True False"


def test_a_scan_with_dates_out_of_range_is_refused_on_a_polars_connection() -> None:
    """D32: a date outside 0001-9999 in a file reaches no run. A connection
    without DuckDB has no view to check the rows over, so the files' statistics
    must show the range, and a file whose statistics do not is refused."""
    import pytest

    pytest.importorskip("polars")
    out = run(
        """
        import datetime, tempfile, os
        import pyarrow as pa, pyarrow.parquet as pq, sverify as sv
        from sverify._scan import Scan
        schema = pa.schema([("d", pa.date32())])
        d = tempfile.mkdtemp()
        good, bad = os.path.join(d, "good.parquet"), os.path.join(d, "bad.parquet")
        pq.write_table(pa.table({"d": pa.array([datetime.date(2020, 1, 1)], pa.date32())}), good)
        pq.write_table(pa.table({"d": pa.array([3_000_000], pa.int32()).cast(pa.date32())}), bad)
        con = sv.connect("polars")
        con.put("good", Scan((good,), schema))
        try:
            con.put("bad", Scan((bad,), schema))
        except Exception as e:
            print(type(e).__name__, "0001" in str(e) or "9999" in str(e), con.has("bad"))
        """
    )
    assert out == "UnsupportedError True False", out


def test_a_view_with_dates_and_a_decimal_sum_loads_on_polars() -> None:
    """No engine checks the rows of a view's state here, and it has no files whose statistics
    could show the range: its columns are read to Arrow and checked (#6872, #6891)."""
    import pytest

    pytest.importorskip("polars")
    out = run(
        """
        import datetime
        from decimal import Decimal
        import ibis, pyarrow as pa, sverify as sv
        from sverify.incremental import Pipeline
        day = datetime.date(2024, 1, 1)
        con = sv.connect("polars")
        con.put("t", pa.table({
            "g": [1, 1], "d": [day, day],
            "h": pa.array([Decimal(5), Decimal(7)], pa.decimal128(30, 0)),
        }))
        t = ibis.table({"g": "int64", "d": "date", "h": "decimal(30, 0)"}, name="t")
        v = Pipeline(con, "polars").view("v", t.group_by("g").agg(s=t.h.sum(), d=t.d.max()))
        print(v.rows())
        """
    )
    assert out == "[(1, Decimal('12'), datetime.date(2024, 1, 1))]", out


def test_duckdb_s_writer_and_rows_name_the_extra() -> None:
    """Where DuckDB's writer or runner is the fallback and the DuckDB engine
    is not installed, the error names its extra (#3624)."""
    out = run(
        """
        sys.modules["sverify_duckdb"] = None
        from sverify import _engines, testing
        for call in (_engines.sql_dialect, lambda: testing.duckdb_rows("{}")):
            try:
                call()
            except Exception as e:
                print(type(e).__name__, "sverify[duckdb]" in str(e))
        """
    )
    assert out.splitlines() == ["EngineMissingError True"] * 2, out


def test_a_bound_polars_table_refuses_every_ibis_execution_path() -> None:
    import pytest

    pytest.importorskip("polars")
    out = run(
        """
        import ibis, pyarrow as pa, sverify as sv
        con = sv.connect("polars")
        con.put("t", pa.table({"k": pa.array([1], pa.int64())}))
        t = con.table("t")
        for call in (lambda: ibis.to_sql(t), lambda: t.compile(), lambda: t.to_pyarrow()):
            try:
                call()
            except NotImplementedError as e:
                print("polars" in str(e))
        """
    )
    assert out.split() == ["True"] * 3, out
