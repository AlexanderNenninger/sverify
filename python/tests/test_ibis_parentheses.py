"""D74's row 23 (ruling 677): the operands whose parentheses Ibis's DuckDB SQL leaves out
(IB-31). A release of Ibis that writes them fails these tests, and the row is taken out."""

import operator
from collections.abc import Callable, Iterator
from typing import Any

import duckdb
import ibis
import ibis.expr.operations as ops
import ibis.expr.types as ir
import pyarrow as pa
import pytest
from ibis.common.annotations import ValidationError
from ibis.common.exceptions import IbisError

import sverify as sv
from sverify.ibis_substrait.numbers import _loses_parentheses

ROWS = pa.table(
    {
        "k": [4, 7, -5, 2, None, 0, -3],
        "m": [3, 2, 1, 2, 3, None, 2],
        "p": [True, False, True, None, True, False, True],
        "q": [False, True, True, True, None, False, None],
    }
)

#: (the operand, what is done to it, Ibis on DuckDB's rows or None where it raises)
FORMS: dict[str, tuple[Callable[[Any], Any], Callable[[Any, Any], Any], list[Any] | None]] = {
    "~k % 5": (lambda t: ~t.k, lambda t, x: x % 5, [-5, -3, -1, -3, None, -1, 2]),
    "~k * 3": (lambda t: ~t.k, lambda t, x: x * 3, [-13, -22, 14, -7, None, -1, 8]),
    "~(k & m)": (lambda t: t.k & t.m, lambda t, x: ~x, [3, 0, 0, 0, None, None, 2]),
    "q == identical": (
        lambda t: t.k.identical_to(t.m),
        lambda t, x: t.q == x,
        [False, False, False, False, False, False, False],
    ),
    "(p & q) identical": (
        lambda t: t.p & t.q,
        lambda t, x: x.identical_to(t.q),
        [True, False, True, None, True, False, True],
    ),
    "(p ^ q) identical": (
        lambda t: t.p ^ t.q,
        lambda t, x: x.identical_to(t.q),
        [True, True, False, False, None, True, None],
    ),
    "~q < p": (lambda t: ~t.q, lambda t, x: x < t.p, [False, True, True, None, None, True, None]),
    "(p < q).isin": (
        lambda t: t.p < t.q,
        lambda t, x: x.isin([False]),
        [False, False, False, None, None, True, None],
    ),
    "(p ^ q) ^ q": (lambda t: t.p ^ t.q, lambda t, x: x ^ t.q, None),  # DuckDB can't read it
}


def _theirs(build: Callable[[Any], Any]) -> list[Any] | None:
    con = ibis.duckdb.connect()
    table = con.create_table("t", ibis.memtable(ROWS))
    try:
        return table.select(v=build(table)).v.to_pyarrow().to_pylist()
    except duckdb.ParserException:
        return None


@pytest.mark.backend("duckdb")
@pytest.mark.parametrize("form", FORMS)
def test_row_23_an_operand_that_loses_its_parentheses(form):
    operand, outer, theirs = FORMS[form]
    assert _theirs(lambda t: outer(t, operand(t))) == theirs
    con = sv.connect("duckdb")
    con.put("t", ROWS)
    t = con.table("t")

    def run(x: Any) -> tuple[Any, list[Any]]:
        report = sv.verify(t.select(v=outer(t, x)), on_inferred="ignore")
        return report.verdict, report.run(con, "duckdb", unverified=True)["v"].to_pylist()

    verdict, ours = run(operand(t))
    assert ours != theirs
    assert run(ibis.coalesce(operand(t))) == (verdict, ours)  # the remedy changes nothing here
    # The remedy: the operand in a call, which a cast to its own type isn't in Ibis's SQL.
    assert _theirs(lambda t: outer(t, ibis.coalesce(operand(t)))) == ours
    assert _theirs(lambda t: outer(t, operand(t).cast(operand(t).type()))) == theirs


UNARY: dict[str, Callable[[Any], Any]] = {
    "~": operator.invert,
    "neg": operator.neg,
    "abs": lambda a: a.abs(),
    "isnull": lambda a: a.isnull(),
    "notnull": lambda a: a.notnull(),
    "text": lambda a: a.cast("string"),
    "isin": lambda a: a.isin([1, 4]),
    "notin": lambda a: a.notin([1, 4]),
    "between": lambda a: a.between(0, 5),
    "like": lambda a: a.like("a%"),
    "ifelse": lambda a: a.ifelse(1, 2),
}
BINARY: dict[str, Callable[[Any, Any], Any]] = {
    "+": operator.add,
    "-": operator.sub,
    "*": operator.mul,
    "/": operator.truediv,
    "//": operator.floordiv,
    "%": operator.mod,
    "**": operator.pow,
    "&": operator.and_,
    "|": operator.or_,
    "^": operator.xor,
    "<<": operator.lshift,
    ">>": operator.rshift,
    "==": operator.eq,
    "!=": operator.ne,
    "<": operator.lt,
    ">=": operator.ge,
    "identical": lambda a, b: a.identical_to(b),
}
S = ibis.table({"k": "int64", "m": "int64", "p": "boolean", "q": "boolean", "s": "string"}, "t")


def _applied(a: Any, others: list[Any]) -> Iterator[tuple[str, Callable[[Any], Any]]]:
    """Each operation with `a` as an operand that Ibis takes."""
    calls: list[tuple[str, Callable[[Any], Any]]] = list(UNARY.items())
    for n, f in BINARY.items():
        for b in others:
            name = b.get_name() if b.op().find(ops.Field) else "2"
            calls.append((f"· {n} {name}", lambda x, f=f, b=b: f(x, b)))
            calls.append((f"{name} {n} ·", lambda x, f=f, b=b: f(b, x)))
    for n, f in calls:
        try:
            if not isinstance(f(a), ir.Value):
                continue
        except (IbisError, ValidationError, AttributeError, TypeError, ValueError):
            continue
        yield n, f


def loses_parentheses(expr: Any) -> bool:
    """Whether Ibis's SQL lacks the parentheses of an operand in `expr`."""
    return any(
        isinstance(x, ops.Value) and _loses_parentheses(node, i == 0, x)
        for node in expr.op().find(ops.Value)
        for i, arg in enumerate(node.__args__)
        for x in (arg if isinstance(arg, tuple) else (arg,))
    )


def test_no_other_operand_loses_its_parentheses():
    """Each operation over each other one, as Ibis writes it, against the operation over the
    operand's stored values: they differ only where `_loses_parentheses` says so."""
    con = duckdb.connect()
    con.register("rows", ROWS)
    con.execute("CREATE TABLE t AS SELECT *, CASE WHEN k > 0 THEN 'ab' ELSE s END s FROM "
                "(SELECT *, CASE WHEN m > 1 THEN 'x' END s FROM rows)")  # fmt: skip

    def rows(expr: Any) -> Any:
        try:
            return repr(con.execute(str(ibis.to_sql(expr, dialect="duckdb"))).fetchall())  # nan
        except duckdb.Error:
            return None

    pairs, differ, other = 0, set(), []
    two = ibis.literal(2)
    for leaf in (S.k, S.p, S.s):
        for inner, f in _applied(leaf, [{"k": S.m, "p": S.q, "s": S.s}[leaf.get_name()], two]):
            operand = f(leaf)
            stored = S.mutate(z=operand)
            try:
                con.execute(f"CREATE OR REPLACE TABLE z AS {ibis.to_sql(stored, dialect='duckdb')}")
            except duckdb.Error:
                continue
            z = ibis.table(stored.schema(), "z")
            fields = {S[c].op(): z[c].op() for c in S.columns}
            for outer, g in _applied(operand, [S.m, S.q, S.s, two]):
                want = rows(z.select(v=g(z.z).op().replace(fields).to_expr()))
                if want is None:
                    continue
                pairs += 1
                if rows(S.select(v=g(operand))) == want:
                    continue
                differ.add(outer)
                if not loses_parentheses(g(operand)):
                    other.append((outer, inner, leaf.get_name()))
    assert pairs > 1000
    assert "neg" not in differ
    assert not any("**" in o for o in differ)
    assert other == []
