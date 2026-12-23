"""The checker's cost stays about linear in an expression's size (#1877).

`x IN (...)` is a left-nested chain of `OR`s. `Expr.absD` once evaluated the
left operand of each `OR` several times, so the cost multiplied with every
literal: 3 s for 11 strings, minutes for 13. A list of 60 now takes well under
a second. The test runs the check in a subprocess with a timeout, so a
regression fails it rather than stalling the worker.
"""

import json
import os
import subprocess
import sys
import textwrap

SCRIPT = textwrap.dedent(
    """
    import ibis
    import sverify as sv

    t = ibis.table({"s": "string", "a": "int64"}, name="t")
    for lits in ([f"v{i % 3}" for i in range(60)], [f"v{i}" for i in range(60)]):
        sv.verify(t.filter(t.s.isin(lits)))
    """
)


def test_a_long_in_list_checks_quickly():
    subprocess.run([sys.executable, "-c", SCRIPT], check=True, timeout=60)


LONG = textwrap.dedent(
    """
    import ibis
    import sverify as sv

    t = ibis.table({"s": "string", "a": "int64"}, name="t")
    report = sv.verify(t.filter(t.s.isin([f"v{i}" for i in range(5000)])))
    assert str(report.verdict) == "proved", report.verdict
    """
)


def test_a_list_of_5000_literals_verifies():
    """The written plan keeps `x IN (...)` one flat `or` of equalities. As a
    chain of `OR`s it nested four JSON levels per literal, and from about
    3,000 literals Python's JSON decoder raised `RecursionError` (#3370);
    the checker's time grew with the square of the list's length (#1902)."""
    subprocess.run([sys.executable, "-c", LONG], check=True, timeout=60)


WIDE = textwrap.dedent(
    """
    import json
    import time

    import ibis
    import sverify as sv

    def seconds(n):
        t = ibis.table({f"c{i}": "int64" for i in range(n)}, name="t")
        start = time.perf_counter()
        sv.verify(t.describe())
        return time.perf_counter() - start

    seconds(4)  # starts the checker and loads its tables outside the timing
    print(json.dumps({n: seconds(n) for n in (30, 60, 120)}))
    """
)


def test_describe_of_a_wide_named_table_grows_about_linearly():
    """`describe()` makes one request with a measure per column. A named table
    is read from the table's facts, and the checker once described its input
    again for each column and each measure, so the time grew with the square
    of the width: 3.4 s to 76 s at 100 columns between 0.11.0 and 0.12.0
    (#5420). Doubling the width may take about twice as long, and a square
    law takes four times; the bound is 3.2 times, and the widest takes under
    20 s (it takes about 1 s when healthy). The proof cache is off, so a
    second run doesn't hide the cost."""
    env = {**os.environ, "SVERIFY_CACHE": "off"}
    out = subprocess.run(
        [sys.executable, "-c", WIDE],
        check=True,
        capture_output=True,
        text=True,
        timeout=300,
        env=env,
    ).stdout
    seconds = {int(n): s for n, s in json.loads(out.splitlines()[-1]).items()}
    assert seconds[120] < 20, seconds
    assert seconds[120] / seconds[60] < 3.2, seconds
    assert seconds[60] / seconds[30] < 3.2, seconds
