"""A chain of additions takes time in line with its length: the readers of a plan, sverify's
SQL writer and the checker, parsed each operand of a sum twice, so each term doubled the
time (#6901)."""

import functools
import json
import operator
import subprocess

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify import _checker
from sverify.ibis_substrait import to_substrait_json
from sverify.sql.core import _base
from sverify_duckdb.dialect import DUCKDB
from sverify_spark.dialect import SPARK

TERMS = 40
DAY = ibis.interval(days=1)


def _sum(kind: str, op=operator.add) -> ibis.Table:
    t = ibis.table({f"c{i}": kind for i in range(TERMS)}, name="t")
    return t.select(v=functools.reduce(op, [t[c] for c in t.columns]))


def _nested(kind: str) -> ibis.Table:
    """`c - (c - (c - …))`, the chain in the second operand."""
    t = ibis.table({"c": kind}, name="t")
    return t.select(v=functools.reduce(lambda e, _: t.c - e, range(TERMS), t.c))


T = ibis.table({"ts": "timestamp(6)", "d": "date"}, name="t")
CHAINS = {
    "integers": _sum("int64"),
    "a difference": _sum("int64", operator.sub),
    "doubles": _sum("float64"),
    "decimals": _sum("decimal(4, 2)"),
    "on the right": _nested("int64"),
    "timestamps on the right": _nested("timestamp(6)"),
    "a timestamp and days": T.select(v=functools.reduce(lambda e, _: e + DAY, range(TERMS), T.ts)),
    "a date and days": T.select(v=functools.reduce(lambda e, _: e + DAY, range(TERMS), T.d)),
}


@pytest.mark.parametrize("dialect", [DUCKDB, SPARK], ids=lambda d: d.name)
@pytest.mark.parametrize("chain", CHAINS)
def test_each_operand_is_parsed_once(monkeypatch, chain, dialect):
    """Counted, since a chain of this length parsed twice per level would never end."""
    calls = 0
    real = _base._Parser.expr

    def counted(self, j, cols):
        nonlocal calls
        calls += 1
        assert calls <= 3 * TERMS + 3, "an operand is parsed more than once"
        return real(self, j, cols)

    monkeypatch.setattr(_base._Parser, "expr", counted)
    _base._parse_plan(json.loads(to_substrait_json(CHAINS[chain])), dialect)
    assert calls > TERMS


@pytest.mark.parametrize("chain", CHAINS)
def test_the_checker_parses_each_operand_once(tmp_path, chain):
    """In a process of its own, since only that can be stopped."""
    plan = tmp_path / "plan.json"
    plan.write_text(to_substrait_json(CHAINS[chain]), encoding="utf-8")
    args = [str(_checker.checker_path()), "--rows", str(plan)]
    done = subprocess.run(args, text=True, capture_output=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_sum_of_many_columns_is_proved_and_runs():
    """With a NULL in one column, and on no row."""
    q = _sum("int32")
    names = [f"c{i}" for i in range(TERMS)]
    report = sv.verify(q, counterexamples=0)
    assert report.verdict == sv.Verdict.PROVED
    some = [[1, 2, None]] + [[1, 2, 3]] * (TERMS - 1)
    for rows, want in ((some, [TERMS, 2 * TERMS, None]), ([[]] * TERMS, [])):
        con = sv.connect()
        con.put("t", pa.table([pa.array(c, pa.int32()) for c in rows], names=names))
        assert report.run(con, "duckdb")["v"].to_pylist() == want
