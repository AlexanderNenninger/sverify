"""The constructs an engine's lowering calls its own call are written as one call (#6093).

A plan is proved on an engine where what runs is generated from Lean or is the engine's own call
(ruling 576). `Lowering.<engine>Own` lists the native constructs that are the second, and Lean
checks that every native construct is in it, a rendering, or refused by the writer
(`Rendering.partition`). Lean doesn't see the writers, so this module writes each listed construct
with its checks on, and fails where the text is more than one function or operator of the engine: a
second one, a branch, a check that raises, or a cast that can change a value or raise (amendment
C)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any, Literal

import ibis
import pytest

from _pipelines import values_under
from sverify._unsupported import UnsupportedError
from sverify.engine import written_plan
from sverify.ibis_substrait import to_substrait_json
from sverify.sql.core import Dec, Lst
from sverify.sql.core import _base as B

#: Constructs no writer writes a function for: a mark is its operand or a test for NULL, a raise
#: the check itself. A black box has a test of its own.
UNCALLED = {
    "UnFn.raise", "UnFn.isNum", "UnFn.dkind", "UnFn.approx", "UnFn.bbox", "BinFn.bbox2",
}  # fmt: skip


def _list(engine: str, name: Literal["calls", "unwritten"]) -> set[str]:
    """The engine's own calls, or what its writer refuses (`--lowering-table`)."""
    from sverify.engine import run_checker

    code, out, err = run_checker(("--lowering-table",), "")
    assert code == 0, err
    return set(json.loads(out)[f"{engine}_own"][name])


# -- the SQL writers -------------------------------------------------------------

D, A, F = Dec(10, 2), B.Field(0), B.Field(1)


def _un(op: Any, kind: B.Kind, **more: Any) -> tuple[B.Expr, list[B.Kind]]:
    return B.Un(op, A, **more), [kind]


def _bin(op: Any, left: B.Kind, right: B.Kind | None = None, **more: Any) -> Any:
    return B.Bin(op, A, F, **more), [left, right or left]


def _dec(op: Any, p: int, s: int, *kinds: B.Kind) -> Any:
    return B.DecOp(op, (A, F)[: len(kinds)], p, s), list(kinds)


#: Every form the SQL writers have for a construct, but the operands its rendering covers.
SQL: dict[str, list[tuple[B.Expr, list[B.Kind]]]] = {
    "UnFn.not": [_un("not", "bool")],
    "UnFn.isNull": [_un("is_null", "int")],
    "UnFn.neg": [_un("neg", "int"), _un("neg", "interval")],
    "UnFn.itof": [_un("itof", "int")],
    "UnFn.fneg": [_un("fneg", "float")],
    "UnFn.ffloor": [_un("ffloor", "float")],
    "UnFn.fceil": [_un("fceil", "float")],
    "UnFn.fround": [_un("fround", "float")],
    "UnFn.froundEven": [_un("froundEven", "float")],
    "UnFn.froundTo": [_un("froundTo", "float", digits=0)],
    "UnFn.narrow": [_un("narrow", "int", digits=32)],
    "UnFn.itos": [_un("itos", "int")],
    "UnFn.dtext": [_un("dtext", D, digits=10, param="2")],
    "UnFn.dtextFull": [_un("dtext", Dec(2, 2), digits=2, param="2")],
    "UnFn.widen": [_un("fwiden", "float")],
    "UnFn.dwiden": [_dec("cast", 12, 4, D)],
    "UnFn.decimal": [_dec("cast", 20, 0, "int")],
    "UnFn.dround": [_dec("cast", 10, 1, D)],
    "UnFn.ftod": [_dec("cast", 10, 2, "float")],
    "UnFn.dtof": [_un("dtof", D)],
    "UnFn.atUtc": [_un("to_instant", "time"), _un("to_naive", "instant")],
    "UnFn.upper": [_un("upper", "str")],
    "UnFn.lower": [_un("lower", "str")],
    "UnFn.length": [_un("length", "str")],
    "UnFn.reverse": [_un("reverse", "str")],
    "UnFn.ascii": [_un("ascii", "str")],
    "UnFn.replace": [_un("replace", "str", param="a", replacement="b")],
    "UnFn.regexExtract": [
        _un("regex_extract", "str", param=p, digits=1) for p in ("a(b)", r"(\w)")
    ],
    "UnFn.regexReplace": [
        _un("regex_replace", "str", param="a", replacement="b", flags=g) for g in ("", "g")
    ],
    "UnFn.md5": [_un("md5", "str")],
    "UnFn.sha256": [_un("sha256", "str")],
    "UnFn.datePart": [
        _un("date_part", "time", param=p)
        for p in ("year", "quarter", "month", "week", "day", "dow", "doy", "hour", "minute",
                  "second", "millisecond", "microsecond")
    ],
    "UnFn.dateTrunc": [
        _un("date_trunc", "time", param=p)
        for p in ("year", "quarter", "month", "week", "day", "hour", "minute", "second",
                  "millisecond", "microsecond")
    ],
    "UnFn.dayPart": [_un("day_part", "date", param=p) for p in ("year", "week", "dow", "hour")],
    "UnFn.dayTrunc": [_un("day_trunc", "date", param=p) for p in ("year", "month", "week", "day")],
    "UnFn.toDate": [_un("to_date", "time")],
    "UnFn.addMonths": [_un("add_months", k, digits=1, param=k) for k in ("time", "date")],
    "UnFn.timeOfDay": [_un("time_of_day", "time"), _un("time_add", "tod", digits=5)],
    "UnFn.asTime": [_un("as_time", "int")],
    "UnFn.dateTime": [_un("date_time", "date")],
    "UnFn.epochUs": [_un("epoch_us", "time")],
    "UnFn.listElement": [_un("list_elem", Lst("int"), digits=0)],
    "UnFn.cardinality": [_un("cardinality", Lst("int"))],
    "UnFn.flatten": [_un("flatten", Lst(Lst("int")))],
    "BinFn.add": [_bin("add", "int"), _bin("add", "time", "interval"), _bin("add", "interval")],
    "BinFn.sub": [_bin("sub", "int"), _bin("sub", "time"), _bin("sub", "time", "interval")],
    "BinFn.mul": [_bin("mul", "int")],
    "BinFn.idiv": [_bin("idiv", "int")],
    "BinFn.eq": [_bin("eq", k) for k in ("int", "float", "str", "date", "time", "bool")],
    "BinFn.lt": [_bin("lt", k) for k in ("int", "float", "str", "date", "time", "bool")],
    "BinFn.and": [_bin("and", "bool")],
    "BinFn.or": [_bin("or", "bool")],
    "BinFn.concat": [_bin("concat", "str")],
    "BinFn.strpos": [_bin("strpos", "str")],
    "BinFn.startsWith": [_bin("starts_with", "str")],
    "BinFn.endsWith": [_bin("ends_with", "str")],
    "BinFn.trim": [
        _bin("trim", "str", sides=s) for s in ((True, True), (True, False), (False, True))
    ],
    "BinFn.levenshtein": [_bin("levenshtein", "str")],
    "BinFn.dateAdd": [_bin("date_add", "date", "int")],
    "BinFn.dadd": [_dec("add", 11, 2, D, D)],
    "BinFn.dsub": [_dec("sub", 11, 2, D, D)],
    "BinFn.dmul": [_dec("mul", 20, 4, D, D)],
    "BinFn.dmod": [_dec("mod", 10, 2, D, D)],
    "BinFn.greatest": [_bin("greatest", k) for k in ("int", "float", "str")],
    "BinFn.least": [_bin("least", k) for k in ("int", "float", "str")],
}  # fmt: skip

#: Words before a bracket that compute nothing: a cast, and the intervals DuckDB writes as calls.
SQL_WORDS = {"CAST", "TRY_CAST", "NOT", "DECIMAL", "TO_MONTHS", "TO_MICROSECONDS"}


def _sql_calls(text: str) -> list[str]:
    """The engine's functions and operators in an expression, and `CASE` for a branch."""
    bare = re.sub(r"'(?:[^']|'')*'", "''", text)
    calls = re.findall(r"\b([A-Za-z_][A-Za-z_0-9]*)\s*\(", bare)
    calls += re.findall(r" (\+|-|\*|//?|%|\|\||div|=|<|AND|OR) ", bare)
    return [w for w in calls if w.upper() not in SQL_WORDS] + re.findall(r"\bCASE\b", bare)


def _dialect(engine: str) -> Any:
    from sverify._plugins import plugins

    dialect = plugins()[engine].dialect
    assert dialect is not None
    return dialect()


def _write(engine: str, expr: B.Expr, kinds: list[B.Kind]) -> str:
    """The SQL of an expression, with its raising checks."""
    return B._Writer(_dialect(engine)).expr(expr, lambda i: "xy"[i], list(kinds), None)


def _casts(text: str, *planned: str) -> list[str]:
    """The casts that may change a value or raise: all but a BIGINT, which holds every integer
    and is written of integers alone here, and the types the plan itself states (`planned`)."""
    bare = re.sub(r"'(?:[^']|'')*'", "''", text)
    types = re.findall(r" AS ([A-Z_]+(?:\([0-9, ]+\))?)\)", bare)
    return [t for t in types if t != "BIGINT" and t not in planned]


def _composed(text: str, expr: B.Expr) -> bool:
    """Is the text more than one call, operator or cast that is not exact?"""
    planned = [f"DECIMAL({expr.p}, {expr.s})"] if isinstance(expr, B.DecOp) else []
    return len(_sql_calls(text)) + len(_casts(text, *planned)) > 1 or "CASE" in text


@pytest.mark.parametrize("engine", ["duckdb", "spark"])
def test_an_own_call_is_one_call(engine: str) -> None:
    """With its checks on: one that raises is a `CASE`, so it makes a composition too."""
    own = _list(engine, "calls") - UNCALLED
    assert not own - SQL.keys(), "no example"
    timed = {"BinFn.add", "BinFn.sub"}  # with a timestamp, a rendering
    composed = {}
    for construct in sorted(own):
        for expr, kinds in SQL[construct]:
            text = _write(engine, expr, kinds)
            if _composed(text, expr) and not (construct in timed and "time" in kinds):
                composed[construct, str(kinds)] = text
    assert not composed


def test_a_black_box_is_the_sql_of_its_row() -> None:
    """A black box's model is the SQL its row holds, so DuckDB's writer puts the arguments in and
    adds nothing. No other engine writes one."""
    from sverify import black_box
    from sverify.sql.core.black_box import KINDS

    assert {"UnFn.bbox", "BinFn.bbox2"} <= _list("duckdb", "calls")
    assert {"UnFn.bbox", "BinFn.bbox2"} <= _list("spark", "unwritten")
    assert {"UnFn.bbox", "BinFn.bbox2"} <= _list("polars", "unwritten")
    for name, row in black_box.SCALARS.items():
        kinds = [KINDS.get(ty, "str") for ty in row.args]
        one = len(kinds) == 1
        expr = B.Un("black_box", A, param=name) if one else B.Bin("black_box", A, F, param=name)
        assert _write("duckdb", expr, kinds) == row.sql.format(*"xy"[: len(kinds)]), name
        with pytest.raises(UnsupportedError):
            _write("spark", expr, kinds)


@pytest.mark.parametrize("engine", ["duckdb", "spark"])
def test_an_unwritten_construct_is_refused(engine: str) -> None:
    for construct in sorted(_list(engine, "unwritten") & SQL.keys()):
        for expr, kinds in SQL[construct]:
            with pytest.raises(UnsupportedError):
                _write(engine, expr, kinds)


# -- Polars's translation ----------------------------------------------------------

COLUMNS = {
    "b": "boolean", "c": "boolean", "x": "int64", "y": "int64", "f": "float64", "g": "float64",
    "s": "string", "t": "string", "ts": "timestamp", "tz": "timestamp('UTC')", "d": "date",
    "p": "decimal(10, 2)", "q": "decimal(2, 2)", "l": "array<int64>", "h": "float32",
    # Last: a written plan reads past a struct no expression uses.
    "r": "struct<a: int64>",
}  # fmt: skip

POLARS: dict[str, list[Callable[[Any], Any]]] = {
    "UnFn.froundTo": [lambda r: r.f.round(2)],
    "UnFn.not": [lambda r: ~r.b],
    "UnFn.isNull": [lambda r: r.x.isnull()],
    "UnFn.itof": [lambda r: r.x.cast("float64")],
    "UnFn.fneg": [lambda r: -r.f],
    "UnFn.ffloor": [lambda r: r.f.floor()],
    "UnFn.fceil": [lambda r: r.f.ceil()],
    "UnFn.fround": [lambda r: r.f.round()],
    "UnFn.ftoi": [lambda r: r.f.cast("int64")],
    "UnFn.narrow": [lambda r: r.x.cast("int32")],
    "UnFn.itos": [lambda r: r.x.cast("string")],
    "UnFn.dtext": [lambda r: r.p.cast("string")],
    "UnFn.dtextFull": [lambda r: r.q.cast("string")],
    "UnFn.widen": [lambda r: r.h.cast("float64")],
    "UnFn.atUtc": [lambda r: r.tz.cast("timestamp")],
    "UnFn.upper": [lambda r: r.s.upper()],
    "UnFn.lower": [lambda r: r.s.lower()],
    "UnFn.length": [lambda r: r.s.length()],
    "UnFn.asTime": [lambda r: r.x.as_timestamp("us")],
    "UnFn.dateTime": [lambda r: r.d.cast("timestamp")],
    "UnFn.strftime": [lambda r: r.ts.strftime("%Y-%m")],
    "UnFn.fmath": [lambda r: r.f.exp(), lambda r: r.f.sin(), lambda r: r.f.atan()],
    "UnFn.dtrunc": [lambda r: r.p.cast("int64")],
    "UnFn.dtof": [lambda r: r.p.cast("float64")],
    "UnFn.dwiden": [lambda r: r.q.cast("decimal(3, 2)")],
    "UnFn.structField": [lambda r: r.r["a"]],
    "UnFn.listElement": [lambda r: r.l[0]],
    "UnFn.cardinality": [lambda r: r.l.length()],
    "BinFn.add": [lambda r: r.x + r.y],
    "BinFn.sub": [lambda r: r.x - r.y],
    "BinFn.mul": [lambda r: r.x * r.y],
    "BinFn.eq": [lambda r: r.x == r.y, lambda r: r.s == r.t, lambda r: r.d == r.d],
    "BinFn.lt": [lambda r: r.x < r.y, lambda r: r.s < r.t],
    "BinFn.and": [lambda r: r.b & r.c],
    "BinFn.or": [lambda r: r.b | r.c],
    "BinFn.fadd": [lambda r: r.f + r.g],
    "BinFn.fsub": [lambda r: r.f - r.g],
    "BinFn.fmul": [lambda r: r.f * r.g],
    "BinFn.fdiv": [lambda r: r.f / r.g],
    "BinFn.fpow": [lambda r: r.f**r.g],
    "BinFn.concat": [lambda r: r.s + r.t],
    "BinFn.startsWith": [lambda r: r.s.startswith("a")],
    "BinFn.endsWith": [lambda r: r.s.endswith("a")],
    "BinFn.fatan2": [lambda r: r.f.atan2(r.g)],
    "BinFn.flogb": [lambda r: r.f.log(2.0)],
    "BinFn.listFn": [lambda r: ibis.array([r.x, r.y])],
}


#: The same with an option set on the call, which no frontend writes.
OPTIONED: dict[str, tuple[Any, ...]] = {
    "UnFn.froundEven": (lambda r: r.f.round(), "round", {"rounding": "TIE_TO_EVEN"}),
    "BinFn.fdivIeee": (lambda r: r.f / r.g, "divide", {"on_division_by_zero": "IEEE"}),
}  # fmt: skip

#: Words before a bracket in Polars's text that compute nothing.
POLARS_WORDS = {"cast", "strict_cast", "col", "Decimal", "Datetime"}


def _translated(build: Callable[[Any], Any], call: str = "", options: Any = ()) -> Any:
    """What Polars's translation gives `build`'s expression over a table of `COLUMNS`. Ibis casts a
    rounded double to an integer; the cast is a construct of its own, so it is left out."""
    pl = pytest.importorskip("polars")
    from sverify_polars.expr import Exprs

    table = ibis.table(COLUMNS, name="r")
    plan = json.loads(written_plan(to_substrait_json(table.select(o=build(table)))))
    names = {
        f.get("functionAnchor", 0): f["name"]
        for f in values_under(plan["extensions"], "extensionFunction")
    }
    for f in values_under(plan, "scalarFunction") if options else ():
        if names[f.get("functionReference", 0)].split(":")[0] == call:
            f["options"] = [{"name": k, "preference": [v]} for k, v in options.items()]
    dtypes = list(pl.from_arrow(ibis.schema(COLUMNS).to_pyarrow().empty_table()).schema.values())
    (project,) = values_under(plan, "project")
    expr = project["expressions"][-1]
    inner = expr.get("cast", {}).get("input", {}).get("scalarFunction")
    rounds = inner and names[inner.get("functionReference", 0)].split(":")[0]
    if rounds in ("floor", "ceil", "round"):
        expr = expr["cast"]["input"]
    return Exprs(names, dtypes)(expr)


def _group(text: str, start: int) -> int:
    """The index after the bracket that closes the one at `start`."""
    depth = 0
    for i in range(start, len(text)):
        depth += {"(": 1, ")": -1}.get(text[i], 0)
        if depth == 0:
            return i + 1
    raise AssertionError(text)


def _unchecked(text: str, flags: set[str]) -> str:
    """Polars's text of a value without the checks around it: each `when` whose condition is an
    issue's, which raises there, by the value of the other rows. Within one, a second `when` keeps
    the bad rows from the engine's function, so it goes too."""
    out, i = "", 0
    while (at := text.find(".when(", i)) >= 0:
        a = _group(text, at + 5)
        b = _group(text, a + 5)
        c = _group(text, b + 10)
        assert text[a : a + 6] == ".then(" and text[b : b + 11] == ".otherwise(", text
        cond, then, other = text[at + 6 : a - 1], text[a + 6 : b - 1], text[b + 11 : c - 1]
        if any(cond in f for f in flags):
            value = _unchecked(other, flags)
        elif then != "null" and other == "null" and flags:
            value = then
        else:
            value = f"CASE({cond}, {then}, {other})"
        out, i = out + text[i:at] + value, c
    return out + text[i:]


#: The checks a row of `Profile.polars` states, by their issue: overflow, and the domains of
#: division and the elementary functions. The report reads the row where the check can fire, and
#: says tested for it; a plan where it can't is proved by the call alone.
ROWED = {"IntegerOverflow", "InfiniteResult", "DomainError", "DivisionByZero", "SubnormalDivisor"}
#: The casts no value of the operand changes under: a column's own type, and the wider integers.
EXACT_CASTS = {"Int64", "Int128", "Float64", "Boolean"}


def _polars_calls(build: Callable[[Any], Any], call: str = "", options: Any = ()) -> list[str]:
    """The functions, operators, branches and casts that are not exact in Polars's text of a
    value, and the checks beside it that no row states."""
    value = _translated(build, call, options)
    rowed = [i for i in value.issues if i.kind.__name__ in ROWED]
    flags = {" ".join(str(i.flag).split()) for i in rowed}
    bare = re.sub(r'"[^"]*"', '""', _unchecked(" ".join(str(value.expr).split()), flags))
    calls = [w for w in re.findall(r"([A-Za-z_0-9]+)\(", bare) if w not in POLARS_WORDS]
    calls += re.findall(r"\) (\+|-|\*|//?|%|==|<|&|\|) \(", bare)
    calls += [t for t in re.findall(r"cast\(([A-Za-z0-9]+)", bare) if t not in EXACT_CASTS]
    return calls + [i.kind.__name__ for i in value.issues if i.kind.__name__ not in ROWED]


def test_an_own_call_is_one_call_on_polars() -> None:
    own = _list("polars", "calls") - UNCALLED
    assert not own - POLARS.keys() - OPTIONED.keys(), "no example"
    forms: list[tuple[str, tuple[Any, ...]]] = [
        (c, (build,)) for c in sorted(own & POLARS.keys()) for build in POLARS[c]
    ]
    forms += [(c, OPTIONED[c]) for c in sorted(own & OPTIONED.keys())]
    composed = {}
    for construct, form in forms:
        calls = _polars_calls(*form)
        if len(calls) > 1 or "CASE" in calls:
            composed[construct] = (calls, str(_translated(*form).expr))
    assert not composed


def test_a_composition_is_not_one_call() -> None:
    """What the tests above count: a second function, an operator beside a function, a branch, a
    raising check, and a cast that can raise each make a composition."""
    for expr, kinds in (
        _bin("flogb", "float"), _bin("ipow", "int"), _bin("date_diff", "date"),
        _un("narrow", "int", digits=32), _un("reverse", "str"), _un("date_time", "date"),
        _un("regex_replace", "str", param=r"\w", replacement="b"),
    ):  # fmt: skip
        for engine in ("duckdb", "spark"):
            assert _composed(_write(engine, expr, kinds), expr), (engine, expr)
    days = B.Bin("add", A, B.Un("narrow", F, digits=32))
    assert _composed("(x + CAST(CAST(y AS BIGINT) AS INTEGER))", days)
    for build in (lambda r: r.p + r.p, lambda r: r.x.try_cast("int32"), lambda r: r.ts.hour()):
        assert len(_polars_calls(build)) > 1
    assert "BadCast" in _polars_calls(lambda r: r.x.cast("int32"))
