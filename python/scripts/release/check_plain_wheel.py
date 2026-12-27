"""Check an install of sverify without extras (`pip install sverify`).

The Wheels workflow runs it against the built wheel, in an environment with
nothing else: no optional package may be installed, `import sverify` must
not need one, a refresh names the extra that runs it (no engine is installed
without `sverify[duckdb]`), the checker reads back the manifest it prints (a wheel's
is built outside a checkout, #5563), and the `sverify` command checks a file. An extra
imported at the top of a module fails here before it breaks a plain install.

    python scripts/release/check_plain_wheel.py [--import-budget SECONDS]
"""

from __future__ import annotations

import argparse
import importlib.util
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

#: The optional packages of the extras (and of extras to come); none may be
#: installed for this check to mean anything.
OPTIONAL = (
    "sverify_duckdb",
    "duckdb",
    "polars",
    "pyspark",
    "deltalake",
    "pyiceberg",
    "hypothesis",
    "pytest",
    "yaml",
    "opentelemetry",
    "openlineage",
    "boto3",
    "keyring",
    "azure",
)

PIPELINE = textwrap.dedent(
    """
    import pyarrow as pa
    import sverify as sv
    from sverify.io import Changes, StaticSource

    t = StaticSource(pa.table({"a": [1, 5]}), name="t")


    @sv.transform(requires={"t": [sv.unique("a")]}, ensures=[sv.unique("a")])
    def big(t):
        return t.filter(t.a > 2)


    node = big(t)
    """
)


def import_seconds(runs: int = 5) -> float:
    """The median wall time of `import sverify` in a fresh interpreter."""
    code = "import time; t = time.perf_counter(); import sverify; print(time.perf_counter() - t)"
    times = [
        float(
            subprocess.run(
                [sys.executable, "-c", code], capture_output=True, text=True, check=True
            ).stdout
        )
        for _ in range(runs)
    ]
    return statistics.median(times)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--import-budget",
        type=float,
        default=5.0,
        help="most seconds `import sverify` may take (median of 5)",
    )
    args = parser.parse_args()

    installed = [m for m in OPTIONAL if importlib.util.find_spec(m) is not None]
    assert not installed, f"optional packages are installed: {installed}"

    import pyarrow as pa

    import sverify as sv
    from sverify.io import StaticSource

    loaded = [m for m in OPTIONAL if m in sys.modules]
    assert not loaded, f"import sverify imported {loaded}"

    # No engine runs plans: a refresh of a node over an in-memory source says
    # which extra to install (the `duckdb` combination runs one).
    t = StaticSource(pa.table({"a": [1, 5]}), name="t")

    @sv.transform()
    def big(t):
        return t.filter(t.a > 2)

    node = big(t)
    try:
        node.refresh()
    except sv.errors.EngineMissingError as e:
        assert "sverify[duckdb]" in str(e), e
    else:
        raise AssertionError("a refresh with no engine installed did not refuse")

    from sverify._checker import checker_path

    with tempfile.TemporaryDirectory() as d:
        manifest = Path(d) / "duckdb.json"
        printed = subprocess.run(
            [checker_path(), "--manifest", "duckdb"], capture_output=True, text=True
        )
        assert printed.returncode == 0, printed.stderr
        manifest.write_text(printed.stdout, encoding="utf-8")
        read = subprocess.run(
            [checker_path(), "--check-manifest", str(manifest)], capture_output=True, text=True
        )
        assert read.returncode == 0, read.stderr

    # The command line on a file of the plain install: the `sverify` script of
    # this environment, asked to refuse what is not proved (`unproved` also
    # contains `proved`, and exit 0 alone admits postconditions checked on data).
    script = shutil.which("sverify", path=str(Path(sys.executable).parent))
    assert script is not None, "no `sverify` console script beside the interpreter"
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "pipeline.py"
        path.write_text(PIPELINE)
        out = subprocess.run(
            [script, "check", "--require-proved", str(path)],
            capture_output=True,
            text=True,
        )
        assert out.returncode == 0, (
            f"sverify check exited {out.returncode}:\n{out.stdout}{out.stderr}"
        )
        assert re.search(r"\bproved\b", out.stdout), out.stdout

    took = import_seconds()
    print(f"import sverify: {took * 1000:.0f} ms (median of 5; budget {args.import_budget:g} s)")
    assert took <= args.import_budget, f"import sverify took {took:.2f} s"
    print("plain install: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
