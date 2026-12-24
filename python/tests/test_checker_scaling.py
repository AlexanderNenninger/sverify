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

    KINDS = ["!int64", "int64", "decimal(18,2)", "string", "float64"]

    def query(kind, n, rep):
        # Each repetition has column names of its own: the checker answers a
        # query it has seen in this process from memory, the proof cache off.
        c = lambda i: f"r{rep}_c{i}"
        if kind == "describe":  # decimals and text have no `describe()` yet
            types = ["!int64", "int64", "float64"]
            t = ibis.table({c(i): types[i % 3] for i in range(n)}, name="t")
            return t.describe()
        t = ibis.table({c(i): KINDS[i % 5] for i in range(n)}, name="t")
        numeric = [x for x in t.columns if x != c(0) and t[x].type().is_numeric()]
        if kind == "groupby":
            return t.group_by(c(0)).aggregate(
                **{f"s_{x}": t[x].sum() for x in numeric},
                **{f"a_{x}": t[x].mean() for x in numeric},
            )
        return t.select(
            **{x: t[x] * 2 if x in numeric else t[x] for x in t.columns}
        )  # arithmetic on every numeric column

    def seconds(kind, n):
        best = None
        for rep in range(3):
            start = time.perf_counter()
            sv.verify(query(kind, n, rep))
            took = time.perf_counter() - start
            best = took if best is None else min(best, took)
            if took > 10:  # past the noise of a runner: one call is evidence enough
                break
        return best

    seconds("describe", 4)  # starts the checker and loads its tables outside the timing
    kinds = ("describe", "groupby", "arithmetic")
    print(json.dumps({k: {n: seconds(k, n) for n in (60, 180)} for k in kinds}))
    """
)


def test_a_wide_named_table_costs_about_linearly_in_its_width():
    """A named table is read from the table's facts, and the checker once
    described its input again for each column and each measure, so the time
    grew with the square of the width: `describe()` took 3.4 s at 100 columns
    in 0.11.0 and 76 s on main, and a GROUP BY with a SUM and an AVG per column,
    or arithmetic on every column, about three times as long as before (#5420,
    #5421). The limit is the ratio of the time at four times the width, the
    minimum of three calls with the proof cache off, so that a second run
    doesn't hide the cost. On main `describe()` doubles its time about 2.4
    times per doubling of the width (about 6 for four times), and a square law
    takes 16, so its limit is 12. Arithmetic on every column and the GROUP BY
    over a mixed table are cubic in the width and were so in 0.11.0 (7.5 to 10
    times per doubling, 56 to 100 for four times); main takes about 5 times per
    doubling (25 for four times), and their limit is 45, which 0.11.0 would
    not meet. No absolute time decides."""
    env = {**os.environ, "SVERIFY_CACHE": "off"}
    out = subprocess.run(
        [sys.executable, "-c", WIDE],
        check=True,
        capture_output=True,
        text=True,
        timeout=900,
        env=env,
    ).stdout
    seconds = json.loads(out.splitlines()[-1])
    for kind, by_width in seconds.items():
        limit = 12 if kind == "describe" else 45
        assert by_width["120"] / by_width["30"] < limit, (kind, by_width)
