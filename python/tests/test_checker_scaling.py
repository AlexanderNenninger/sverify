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

import pytest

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


SIGN = textwrap.dedent(
    """
    import ibis
    import sverify as sv

    report = sv.verify(
        "SELECT COALESCE(CAST(sign(x) AS INTEGER), i) AS o FROM t",
        tables={"t": ibis.schema({"x": "float64", "i": "int32", "a": "int32", "b": "int32"})},
        requires={"t": [f"{c} BETWEEN -10 AND 100 OR {c} IS NULL" for c in ("i", "a", "b")]},
        counterexamples=0,
    )
    assert str(report.verdict) == "proved", report.verdict
    """
)


def test_a_nested_case_with_preconditions_verifies():
    """`COALESCE` over a cast of a double's sign is a chain of projections. For each check of it
    that the plan leaves out, the checker described the rows below once per engine, though no
    operation of the query can overflow a double: 9 s without a precondition, 53 s with two
    and over a minute with three (#6558)."""
    env = {**os.environ, "SVERIFY_CACHE": "off"}
    subprocess.run([sys.executable, "-c", SIGN], check=True, timeout=60, env=env)


WIDE = textwrap.dedent(
    """
    import json
    import sys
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

    def seconds(kind, n, rep):
        start = time.perf_counter()
        sv.verify(query(kind, n, rep))
        return time.perf_counter() - start

    seconds("describe", 4, 0)  # starts the checker and loads its tables outside the timing
    kind, limit = sys.argv[1], float(sys.argv[2])
    ratios = []
    for rep in range(0, 10, 2):
        before = seconds(kind, 60, rep)
        wide = seconds(kind, 180, rep)
        ratios.append(wide / min(before, seconds(kind, 60, rep + 1)))
        if ratios[-1] < limit:
            break
    print(json.dumps(ratios))
    """
)


@pytest.mark.slow
@pytest.mark.parametrize(("kind", "limit"), [("describe", 7), ("groupby", 13), ("arithmetic", 35)])
def test_a_wide_named_table_stays_within_its_scaling_limit(kind, limit):
    """A named table is read from the table's facts, and the checker once
    described its input again for each column and each measure, so the time
    grew with the square of the width: `describe()` of 100 columns took 2.4 s in
    0.11.0 and 44.8 s in 0.12.0, and a GROUP BY with a SUM and an AVG per
    column, or arithmetic on every column, about three times as long as before
    (#5420, #5421). The limit is the ratio of the time at 180 columns to the
    time at 60, with the proof cache off and a query of its own for each call,
    so that neither a second run nor the checker's memory of a query hides the
    cost.

    The runner's other work changes the time of a call by up to 1.8 times
    (#6288). So each round times 60 columns right before and right after 180,
    and takes the quicker of the two: a runner that stays slow keeps the ratio.
    A round over the limit is timed again, up to five times, and the test fails
    when all are over it. Measured on three GitHub runners: main takes 4.9 to
    5.5 times as long for `describe()`, 15 to 17 for the GROUP BY and 7 to 8
    for the arithmetic; 0.12.0 took 9.5 to 9.9, 58 to 64 and 57 to 59. The
    limits, 7 and 35, lie between. Since #6485 the GROUP BY takes 8 to 9 times as
    long, against 15 to 18 before it on the same machine, so its limit is 13.
    With other work that starts and stops at random, 96 runs of `describe()` on
    main needed at most two rounds, and none of 15 rounds on 0.12.0 came under 7.9."""
    env = {**os.environ, "SVERIFY_CACHE": "off"}
    out = subprocess.run(
        [sys.executable, "-c", WIDE, kind, str(limit)],
        check=True,
        capture_output=True,
        text=True,
        timeout=900,
        env=env,
    ).stdout
    ratios = json.loads(out.splitlines()[-1])
    assert min(ratios) < limit, (kind, ratios)
