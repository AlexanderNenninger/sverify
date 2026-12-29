"""Random DuckDB SQL, against DuckDB itself: does sverify read a query as DuckDB
does (#5335 to #5354)?

The other fuzzers write their queries from plans, so they never produce the odd
forms: a clause after a parenthesis, an alias that names fewer columns, a
`QUALIFY` in a CTE. This one composes the text from DuckDB's grammar and puts
each clause wherever the syntax allows it. Each query runs on DuckDB as written
and through sverify, and the two must agree on

- the rows, and their order where the text ends in an `ORDER BY`;
- the names of the columns, and whether each is a number, text or a boolean.

sverify's side runs twice: `Report.run` over tables it is given, and
`Report.to_sql` over stored DuckDB tables, which have statistics (#5352).

Ties would hide a lost sort, so there are none to speak of (`Grammar.total`):
every sort goes on to all columns, and every `LIMIT`, `OFFSET` and window has
one. Where DuckDB's own result still changes with the order of its input, the
query is not compared (`open`).

Most queries are refused by sverify or by DuckDB. Constructs known to be refused
come in one query of ten (`Grammar.odd`), so a new one shows, and the search
still compares enough. If fewer than `FLOOR` of the queries DuckDB runs are
compared, that is a finding of its own (`sparse`): refusals that grow would
otherwise empty the search without a word.

Two tables are fixed and tidy. Two more have odd types, values and names, and share some
columns, so that a `NATURAL JOIN` meets them; new ones are drawn every few queries (`untidy`).

`--engine polars` and `--engine spark` run what is proved on that engine instead, against the
same answer: such a query's rows are the same on every engine.

A finding holds its seed, those tables, the query and a shortened one (`shrink`). A confirmed
wrong result gets an issue with the label `escaped-wrong-result`.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import random
import re
import time
import warnings
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa

import sverify as sv
from sverify import _engines
from sverify.cli._limits import Budget, BudgetExceeded
from sverify.errors import PreconditionError
from sverify_dev import untidy
from sverify_dev.fuzz import Counts, said
from sverify_dev.route_pins import ENGINES

Type = str
"""`i`: an integer, `s`: text, `b`: a boolean, `r`: a double. The rest are types of the untidy
table: `n`: an integer up to its type's limits, `f`: a float32, `m`: a decimal, and `e:` or
`o:` with the type's name: an ENUM, and any that is only stored, compared and counted."""
Col = tuple[str, str, Type]
"""A column in scope: the name of its relation (or none), its own as SQL writes it, its type."""
Out = tuple[str, Type]


def _tidy(name: str, columns: dict[str, str], *rows: tuple[str, ...]) -> untidy.Table:
    return untidy.Table(tuple(columns.items()), rows, name)


_T = {"a": "INTEGER", "b": "VARCHAR", "c": "BIGINT"}
_U = {"a": "INTEGER", "d": "BIGINT", "e": "VARCHAR"}
#: Rows with NULLs, repeated values and values the two tables share; the second set
#: has an empty table, the third is one row each.
DATA: list[dict[str, untidy.Table]] = [
    {
        "t": _tidy(
            "t",
            _T,
            *(("1", "'x'", "10"), ("2", "'y'", "20"), ("2", "'x'", "30")),
            *(("3", "NULL", "40"), ("NULL", "'z'", "50"), ("5", "'y'", "NULL")),
        ),
        "u": _tidy(
            "u",
            _U,
            *(("2", "5", "'y'"), ("3", "1", "'x'"), ("3", "4", "'q'")),
            *(("7", "2", "NULL"), ("NULL", "9", "'z'")),
        ),
    },
    {
        "t": _tidy("t", _T, ("1", "'x'", "1"), ("1", "'y'", "2"), ("NULL", "NULL", "3")),
        "u": _tidy("u", _U),
    },
    {"t": _tidy("t", _T, ("2", "'y'", "2")), "u": _tidy("u", _U, ("2", "3", "'y'"))},
]
#: The columns of the two, by the part they play in a query.
TABLES: dict[str, list[Out]] = {
    name: [(c, "s" if sql == "VARCHAR" else "i") for c, sql in table.columns]
    for name, table in DATA[0].items()
}
#: The queries drawn over each pair of untidy tables.
QUERIES = 8
#: Bounds under which the arithmetic drawn here mostly stays in its types, so that
#: most queries are proved.
REQUIRES = {
    name: [f"{c} IS NULL OR {c} BETWEEN 0 AND 100" for c, ty in cols if ty == "i"]
    for name, cols in TABLES.items()
}
#: The doubles that comparisons use.
REALS = ["0.1", "0.2", "0.3", "0.4", "0.5", "0.8", "1.0", "1.4"]

#: What a run with no finding speaks for, printed with its counts.
COVERS = (
    "sverify on {engine} against DuckDB itself; columns of "
    f"{', '.join(kind.sql for kind in untidy.KINDS)}, with NULL and the types' extreme values. "
    "Not covered: windows over anything but integers, Ibis expressions, stored results that are "
    "refreshed, {others}"
)


def covers(engine: str) -> str:
    others = ", ".join(_engines.title(e) for e in ENGINES if e != engine)
    return COVERS.format(engine=_engines.title(engine), others=others)


#: The least share of the queries DuckDB runs that must be compared.
FLOOR = 0.2
#: Fewer queries than this say nothing about the share.
ENOUGH = 200
#: The seconds one query may take, on DuckDB and through sverify together. Most take well
#: under one; a query that fills Spark's heap never ends (#6483).
LIMIT = 60.0


def roles(table: untidy.Table) -> list[Out]:
    """The columns of an untidy table as the grammar reads them; its key is a plain integer."""
    key, *others = table.kinds()
    named = [
        (untidy.quoted(c), f"{kind.role}:{kind.sql}" if kind.role in "eo" else kind.role)
        for c, kind in others
    ]
    return [(key[0], "i"), *named]


#: How sverify refuses, by exception.
REFUSALS = (
    "ProducerUnsupported",
    "RouteError",
    "SqlUnsupported",
    "Unsupported",
    "UnsupportedError",
    "WriterUnsupported",
)


# --- the grammar --------------------------------------------------------------------


class Grammar:
    """One random query. The methods return SQL text, those of relations and
    queries with the columns they give."""

    def __init__(self, rng: random.Random, tables: Sequence[untidy.Table]) -> None:
        self.rng = rng
        self.odd_tables = {untidy.quoted(table.name): roles(table) for table in tables}
        self.tables = TABLES | self.odd_tables
        self.names = 0
        self.helpers: set[str] = set()
        self.odd = rng.random() < 0.1
        """May the query hold constructs sverify is known to refuse?"""
        self.top = True

    def p(self, chance: float) -> bool:
        return self.rng.random() < chance

    def pick(self, options: Sequence[Any]) -> Any:
        return self.rng.choice(options)

    def draw(self, options: Sequence[str], odd: Sequence[str] = ()) -> str:
        return self.pick([*options, *odd] if self.odd else options)

    def name(self, kind: str) -> str:
        self.names += 1
        if kind == "o" and self.p(0.04):  # an output named as one of sverify's own columns
            helper = untidy.quoted(untidy.helper_name(self.rng))
            if helper not in self.helpers:
                self.helpers.add(helper)
                return helper
        return f"{kind}{self.names}"

    def table(self) -> str:
        """A table to read: more often than not an untidy one."""
        return self.pick(sorted(self.odd_tables if self.p(0.6) else TABLES))

    # Expressions

    def column(self, scope: Sequence[Col], ty: Type) -> str | None:
        fits = [c for c in scope if c[2] == ty]
        if not fits:
            return None
        rel, name, _ = self.pick(fits)
        shared = sum(fold(c[1]) == fold(name) for c in scope) > 1
        return f"{rel}.{name}" if rel and (shared or self.p(0.4)) else name

    def literal(self, ty: Type) -> str:
        if ty[0] in "eo":
            kind = untidy.BY_SQL[ty[2:]]
            return kind.literal(self.pick([*kind.plain, *kind.extreme, "NULL"]))
        return self.pick(
            {
                "i": ["0", "1", "2", "3", "-1", "NULL"],
                # Texts that a cast to another type takes, in silence.
                "s": [
                    "'x'",
                    "'y'",
                    "''",
                    "'007'",
                    "'true'",
                    "'2024-01-01'",
                    "NULL",
                    "NULL::VARCHAR",
                ],
                "b": ["TRUE", "FALSE", "NULL"],
                "r": [f"{x}::DOUBLE" for x in REALS] + ["CAST(1 AS DOUBLE)", "NULL::DOUBLE"],
                "f": ["0.5::FLOAT", "NULL::FLOAT"],
                "m": ["0.30", "1.5", "NULL::DECIMAL(8, 2)"],
                "n": ["1::SMALLINT", "NULL::INTEGER"],
            }[ty]
        )

    def types(self, scope: Iterable[Col], often: str) -> list[Type]:
        """The types to draw from: `often`, with doubles where a column in scope has a
        fraction, and the columns' own, as many as the rest."""
        own = [c[2] for c in scope if c[2] not in ("i", "s")]
        drawn = [*own, *["r"] * any(ty in "rfmn" for ty in own)]
        return [*often, *(drawn * len(often))[: len(often)]]

    def expr(self, scope: Sequence[Col], ty: Type, depth: int = 2, sub: bool = True) -> str:
        if depth <= 0 or self.p(0.3):
            found = self.column(scope, ty) if self.p(0.8) else None
            if found is None and ty == "i":
                found = self.widened(scope)
            return found or self.literal(ty)
        if self.p(0.12):
            return f"({self.expr(scope, ty, depth, sub)})"

        def e(other: Type | None = None) -> str:
            return self.expr(scope, other or ty, depth - 1, sub)

        if sub and ty != "b" and self.p(0.06):
            query, [(name, _)] = self.query(1, scope if self.odd else (), want=[ty])
            return f"(SELECT max({name}) FROM ({query}) AS {self.name('s')})"
        forms = {"i": self.integer, "s": self.text, "b": self.condition, "r": self.real}
        if ty in forms:
            return forms[ty](e, scope, sub)
        if ty[0] in "eo" or self.p(0.3):
            return self.other(e, ty)
        # A float32, a decimal or a narrow integer is a column, a literal or a cast.
        own = {"f": "FLOAT", "m": "DECIMAL(8, 2)", "n": "SMALLINT"}[ty]
        return (self.column(scope, ty) or self.literal(ty)) if self.p(0.7) else f"({e('r')})::{own}"

    def other(self, e: Callable[..., str], ty: Type) -> str:
        """What every type has: a choice between two values."""
        return self.pick(
            [
                lambda: f"CASE WHEN {e('b')} THEN {e()} ELSE {e()} END",
                lambda: f"CASE WHEN {e('b')} THEN {e()} END",
                lambda: f"coalesce({e()}, {e()})",
                lambda: f"nullif({e()}, {e()})",
                lambda: f"if({e('b')}, {e()}, {e()})",
                lambda: f"{self.pick(['greatest', 'least'])}({e()}, {e()})",
            ]
        )()

    def untidy(self, scope: Sequence[Col]) -> str | None:
        """A comparison of an untidy column with a value, or a column, of another type."""
        cols = [c for c in scope if c[2] not in ("i", "s", "b")]
        if not cols:
            return None
        ty = self.pick(cols)[2]
        x = self.column(scope, ty)
        op = self.pick(["=", "<>", "<", "<=", ">", ">="])
        if ty in "nfrm":
            other = self.column(scope, self.pick("nfrmi")) or self.pick(REALS)
            return f"{x} {op} {self.pick([*REALS, '1', '0', '100', other, other, other])}"
        return f"{x} {op} {self.pick(untidy.BY_SQL[ty[2:]].plain)}"

    def real(self, e: Callable[..., str], scope: Sequence[Col], sub: bool) -> str:
        """A double: a column of any width cast to it, and arithmetic on two such."""

        def wide() -> str:
            ty = self.pick("ffffimn")
            x = self.column(scope, ty) or e(ty)
            return self.pick([f"{x}::DOUBLE", f"CAST({x} AS DOUBLE)", f"({x})::DOUBLE"])

        def x() -> str:
            return wide() if self.p(0.6) else e()

        op = self.pick("+-*")
        return self.pick(
            [
                *[lambda: f"{x()} {op} {x()}"] * 4,
                *[lambda: f"({x()} {op} {x()})"] * 3,
                *[wide] * 2,
                lambda: f"{x()} / {self.pick(['2', '3.0::DOUBLE', '4'])}",
                lambda: f"{x()} / ({x()} + 200)",
                lambda: f"CASE WHEN {e('b')} THEN {x()} ELSE {x()} END",
                lambda: f"coalesce({x()}, {x()})",
                lambda: f"abs({x()})",
                lambda: f"-({x()})",
                lambda: f"{self.pick(['greatest', 'least'])}({x()}, {x()})",
            ]
        )()

    def widened(self, scope: Sequence[Col]) -> str | None:
        """Arithmetic on two narrow columns cast to BIGINT, which their own type can't hold."""
        if (x := self.column(scope, "n")) is None:
            return None
        y = self.column(scope, "n")
        cast = self.pick(["{}::BIGINT", "CAST({} AS BIGINT)"])
        return f"({cast.format(x)} {self.pick('+-*')} {cast.format(y)})"

    def integer(self, e: Callable[..., str], scope: Sequence[Col], sub: bool) -> str:
        if self.p(0.4) and (x := self.widened(scope)):
            return x
        if self.p(0.15) and (x := self.column(scope, "n")):  # beside a wider integer
            y = e()
            return self.pick(
                [f"{x} + {y}", f"{x} * {y}", f"coalesce({x}, {y})", f"greatest({y}, {x})"]
                + [f"CASE WHEN {e('b')} THEN {x} ELSE {y} END", f"sign({x})"]
            )
        op = self.pick("+-*")
        forms = {
            "operator": lambda: f"{e()} {op} {e()}" if self.p(0.6) else f"({e()} {op} {e()})",
            "case": lambda: (
                f"CASE WHEN {e('b')} THEN {e()}"
                + (f" WHEN {e('b')} THEN {e()}" if self.p(0.3) else "")
                + (f" ELSE {e()}" if self.p(0.6) else "")
                + " END"
            ),
            "case of": lambda: f"CASE {e()} WHEN {e()} THEN {e()} ELSE {e()} END",
            "cast": lambda: self.pick(
                [
                    f"CAST({e()} AS BIGINT)",
                    f"({e()})::BIGINT",
                    f"({e()})::INTEGER::BIGINT",
                    f"({e()})::{self.pick(['SMALLINT', 'INTEGER'])}",
                ]
            ),
            "of a condition": lambda: f"({e('b')})::INTEGER",
            "try_cast": lambda: f"TRY_CAST({e('s')} AS INTEGER)",
            "minus": lambda: f"-({e()})" if self.p(0.7) else f"- {e()}",
            "if": lambda: f"if({e('b')}, {e()}, {e()})",
            "coalesce": lambda: f"coalesce({e()}, {e()})",
            "nullif": lambda: f"nullif({e()}, {e()})",
            "abs": lambda: f"abs({e()})",
            "length": lambda: f"length({e('s')})",
            "extreme": lambda: f"{self.pick(['greatest', 'least'])}({e()}, {e()})",
        }
        return forms[self.pick(["operator", "operator", *forms])]()

    def text(self, e: Callable[..., str], scope: Sequence[Col], sub: bool) -> str:
        cols = [c for c in scope if c[2] not in ("i", "s")]
        if cols and self.p(0.25):  # any type as text
            x = self.column(scope, self.pick(cols)[2])
            return self.pick([f"{x}::VARCHAR", f"CAST({x} AS VARCHAR)", f"{x} || {e()}"])
        return self.pick(
            [
                lambda: f"{e()} || {e()}",
                lambda: f"upper({e()})",
                lambda: f"CASE WHEN {e('b')} THEN {e()} ELSE {e()} END",
                lambda: f"CASE WHEN {e('b')} THEN {e()} WHEN {e('b')} THEN {e()} ELSE {e()} END",
                lambda: f"{self.pick(['greatest', 'least'])}({e()}, {e()})",
                lambda: f"coalesce({e()}, {e()})",
                lambda: f"if({e('b')}, {e()}, {e()})",
                lambda: f"nullif({e()}, {e()})",
                lambda: f"({e('i')})::VARCHAR",
                lambda: f"substr({e()}, 1, 1)",
                lambda: f"concat({e()}, {e()})",
            ]
        )()

    def condition(self, e: Callable[..., str], scope: Sequence[Col], sub: bool) -> str:
        if self.p(0.2) and (x := self.untidy(scope)):
            return x
        op = self.pick(["=", "<>", "<", "<=", ">", ">=", "!=", "=="])
        no = self.pick(["", "NOT "])
        ty = self.pick(self.types(scope, "iis"))
        at = self.pick(self.types(scope, "i"))

        def among() -> str:
            return self.query(1, scope if self.odd else (), want=["i"])[0]

        forms: dict[str, Callable[[], str]] = {
            "compare": lambda: (
                f"{e(ty)} {op} {self.pick(REALS)}"
                if ty == "r" and self.p(0.5)
                else f"{e(ty)} {op} {e(ty)}"
            ),
            "and": lambda: f"{e()} {self.pick(['AND', 'OR'])} {e()}",
            "in parentheses": lambda: f"({e()} {self.pick(['AND', 'OR'])} {e()})",
            "not": lambda: f"NOT {e()}" if self.p(0.5) else f"NOT ({e()})",
            "null": lambda: self.pick(
                [f"{e(ty)} IS {no}NULL", f"({e(ty)}) ISNULL", f"({e(ty)}) NOTNULL"]
            ),
            "in": lambda: (
                f"{e(at)} {no}IN ({', '.join(e(at) for _ in range(self.rng.randint(1, 3)))})"
            ),
            "between": lambda: f"{e(at)} {no}BETWEEN {e(at)} AND {e(at)}",
            "distinct": lambda: f"{e(at)} IS {no}DISTINCT FROM {e(at)}",
            "like": lambda: f"{e('s')} {no}{self.pick(['LIKE', 'ILIKE'])} {self.pick(LIKES)}",
            "is": lambda: f"({e()}) IS {no}{self.pick(['TRUE', 'FALSE'])}",
            "chain": lambda: self.pick(
                [
                    f"{e('i')} + {e('i')} > {e('i')} AND NOT {e('i')} = {e('i')} OR {e()}",
                    f"NOT {e('i')} IS NULL AND {e()}",
                    f"{e('i')} IN (1, 2) = {e()}",
                    f"{e('s')} || {e('s')} LIKE '%x%'",
                    f"NOT {e('i')} BETWEEN 1 AND 2 AND {e()}",
                ]
            ),
        }
        if sub:
            forms |= {
                "in query": lambda: f"{e('i')} {no}IN ({among()})",
                "exists": lambda: f"{no}EXISTS ({among()})",
            }
        if self.odd:
            forms |= {
                "row": lambda: f"({e('i')}, {e('s')}) = ({e('i')}, {e('s')})",
                "row in": lambda: f"({e('i')}, {e('i')}) IN ((1, 2), (2, {e('i')}))",
            }
            if sub:
                forms["all"] = lambda: f"{e('i')} {op} {self.pick(['ALL', 'ANY'])} ({among()})"
        return forms[self.pick(["compare", "compare", *forms])]()

    # Sorts and windows

    @staticmethod
    def total(scope: Iterable[Col]) -> list[str]:
        """Every column in scope: the keys that leave no tie but equal rows."""
        return [f"{rel}.{name}" if rel else name for rel, name, _ in scope]

    def direction(self) -> str:
        nulls = self.pick(["", "", "", " NULLS FIRST", " NULLS LAST"])
        return self.pick(["", "", " ASC", " DESC"]) + nulls

    def key(self, scope: Sequence[Col], outputs: int) -> str:
        if outputs and self.p(0.3):
            at = self.rng.randint(1, outputs)
            form = self.draw(["{}", "{}", "({})", "(({}))"], ["-(-{})", "+{}"])
            return form.format(at)
        key = self.expr(scope, self.pick(self.types(scope, "iis")), self.pick([0, 0, 1]), sub=False)
        # A bare literal is a position, or a key DuckDB rejects.
        bare = re.fullmatch(r"[-( ]*(\d+|'\w*'|NULL)[) ]*", key)
        return (self.column(scope, "i") or "1 + 1") if bare else key

    def order(self, scope: Sequence[Col], outputs: int = 0) -> str:
        """A sort's keys: one or two drawn, then all columns: a window's in scope,
        a query's own by position (`outputs`)."""
        drawn = [self.key(scope, outputs) + self.direction() for _ in range(self.pick([1, 1, 2]))]
        rest = [str(i + 1) for i in range(outputs)] if outputs else self.total(scope)
        return ", ".join([*drawn, *rest])

    def over(self, scope: Sequence[Col], named: Sequence[str]) -> str:
        if named and self.p(0.5):
            return f"OVER {self.pick(named)}"
        part = ""
        if self.p(0.5):
            types = self.types(scope, "is")
            keys = [self.expr(scope, self.pick(types), 1, False) for _ in range(self.pick([1, 2]))]
            part = f"PARTITION BY {', '.join(keys)} "
        frame = ""
        if self.p(0.25):
            unit = self.pick(["ROWS", "RANGE"])
            # RANGE counts from the one key's value, and here there are several.
            frame = f" {unit} {self.pick(FRAMES if unit == 'ROWS' else FRAMES[:2])}"
        return f"OVER ({part}ORDER BY {self.order(scope)}{frame})"

    def window(self, scope: Sequence[Col], named: Sequence[str]) -> str:
        x = self.expr(scope, "i", 1, False)
        call = self.draw(
            [
                "row_number()",
                "rank()",
                "dense_rank()",
                "count(*)",
                "ntile(2)",
                f"sum({x})",
                f"count({x})",
                f"max({x})",
                f"lag({x})",
                f"lead({x}, 1, 0)",
                f"first_value({x})",
                f"last_value({x})",
                f"nth_value({x}, 2)",
                f"sum({x}) FILTER (WHERE {self.expr(scope, 'b', 1, False)})",
            ],
            [f"lag({x} IGNORE NULLS)", f"count(DISTINCT {x})"],
        )
        return f"{call} {self.over(scope, named)}"

    def aggregate(self, scope: Sequence[Col], ty: Type) -> str:
        keep = ""
        if self.p(0.3):
            keep = f" FILTER ({self.pick(['WHERE ', ''])}{self.expr(scope, 'b', 1, False)})"
        x = self.expr(scope, ty, 1, False)
        if ty == "s":
            keys = ", ".join(self.total(scope))
            joined = [f"string_agg({x}, ',' ORDER BY {keys})"] if keys else []
            return self.draw([f"min({x})", f"max({x})"], joined) + keep
        if ty == "r":
            of = self.column(scope, self.pick("nfrm")) or x
            return (
                f"{self.pick(['sum', 'avg'])}({of})::DOUBLE{keep}"
                if self.p(0.5)
                else (f"{self.pick(['min', 'max'])}({x}){keep}")
            )
        if ty != "i":
            return f"{self.pick(['min', 'max'])}({x}){keep}"
        seen = self.column(scope, self.pick(self.types(scope, "i")))
        if seen and self.p(0.25):
            return f"count({self.pick(['', 'DISTINCT '])}{seen}){keep}"
        plain = ["count(*)", "count()", f"count({x})", f"sum({x})", f"min({x})", f"max({x})"]
        return self.pick([*plain, f"count(DISTINCT {x})", f"sum(DISTINCT {x})"]) + keep

    # Relations

    def alias(self, cols: Sequence[Out], some: bool = True) -> tuple[str, list[Col]]:
        """An alias, which may name all the columns, none, or `some`."""
        rel = self.name("r")
        word = self.pick(["AS ", ""])
        if cols and self.p(0.35):
            least = 1 if some else len(cols)
            names = [self.name("k") for _ in range(self.rng.randint(least, len(cols)))]
            out = [(rel, names[i] if i < len(names) else c, ty) for i, (c, ty) in enumerate(cols)]
            return f"{word}{rel}({', '.join(names)})", out
        return f"{word}{rel}", [(rel, c, ty) for c, ty in cols]

    def relation(self, depth: int, ctes: Sequence[tuple[str, list[Out]]]) -> tuple[str, list[Col]]:
        deep = ["query"] * 3 + ["join"] * self.odd if depth > 0 else []
        named = ["cte"] * 2 if ctes else []
        kind = self.pick(["table"] * 5 + ["values", "function", *deep, *named])
        if kind == "cte":
            name, cols = self.pick(ctes)
            if self.p(0.4):
                return name, [(name, c, ty) for c, ty in cols]
            alias, scope = self.alias(cols)
            return f"{name} {alias}", scope
        if kind == "query":
            query, cols = self.query(depth - 1, ctes=ctes)
            alias, scope = self.alias(cols)
            return f"({query}) {alias}", scope
        if kind == "join":
            text, scope = self.joined(depth - 1, ctes)
            return f"({text})", scope
        if kind == "values":
            types = [self.pick("iis") for _ in range(self.rng.randint(1, 3))]
            rows = {tuple(self.constant(ty) for ty in types) for _ in range(self.pick([1, 2, 3]))}
            alias, scope = self.alias([(f"col{i}", ty) for i, ty in enumerate(types)], self.odd)
            body = ", ".join(f"({', '.join(row)})" for row in sorted(rows))
            return f"(VALUES {body}) {alias}", scope
        if kind == "function":
            rel, name = self.name("r"), self.name("k")
            call = self.draw(["range(3)", "generate_series(1, 3)"], ["unnest([1, 2, 4])"])
            return f"{call} AS {rel}({name})", [(rel, name, "i")]
        name = self.table()
        cols = self.tables[name]
        if self.odd and self.p(0.2):
            return f"{name} TABLESAMPLE 100%", [(name, c, ty) for c, ty in cols]
        if self.p(0.5):
            alias, scope = self.alias(cols)
            return f"{name} {alias}", scope
        return name, [(name, c, ty) for c, ty in cols]

    def constant(self, ty: Type) -> str:
        return self.pick(["1", "2", "3", "NULL"] if ty == "i" else ["'x'", "'y'"])

    def joined(
        self, depth: int, ctes: Sequence[tuple[str, list[Out]]] = ()
    ) -> tuple[str, list[Col]]:
        text, scope = self.relation(depth, ctes)
        for _ in range(self.pick([0, 0, 1, 1, 2])):
            right, cols = self.relation(depth, ctes)
            if {c[0] for c in cols} & {c[0] for c in scope}:
                break  # two relations of one name
            text, scope = self.join(text, scope, right, cols)
        return text, scope

    def join(
        self, left: str, scope: list[Col], right: str, cols: list[Col]
    ) -> tuple[str, list[Col]]:
        both = scope + cols
        names, others = [fold(c[1]) for c in scope], [fold(c[1]) for c in cols]
        shared = [n for n in names if names.count(n) == 1 and others.count(n) == 1]
        written = {fold(c[1]): c[1] for c in scope}
        side = self.pick(["", "INNER ", "LEFT ", "LEFT OUTER ", "RIGHT ", "FULL ", "FULL OUTER "])
        merge = ["using", "using", "natural"] if shared else []
        kind = self.draw(["on", "on", "on", "cross", "comma", "semi", *merge], ["positional"])
        on = self.expr(both, "b", 1, False)
        if kind in ("using", "natural"):
            keys = [self.pick(shared)] if kind == "using" else shared
            if kind == "natural" and set(names) & set(others) != set(shared):
                kind, keys = "using", shared[:1]
            merged: list[Col] = [
                ("", written[n], next(c[2] for c in scope if fold(c[1]) == n)) for n in keys
            ]
            rest = [c for c in both if fold(c[1]) not in keys]
            if kind == "natural":
                return f"{left} NATURAL {side}JOIN {right}", merged + rest
            return f"{left} {side}JOIN {right} USING ({written[keys[0]]})", merged + rest
        if kind == "semi":
            return f"{left} {self.pick(['SEMI', 'ANTI'])} JOIN {right} ON {on}", scope
        word = {"cross": " CROSS JOIN", "comma": ",", "positional": " POSITIONAL JOIN"}
        if kind in word:
            return f"{left}{word[kind]} {right}", both
        return f"{left} {side}JOIN {right} ON {on}", both

    # Queries

    def tail(self, cols: Sequence[Out], scope: Sequence[Col] = ()) -> str:
        """An `ORDER BY`, a `LIMIT` and an `OFFSET`, or some of them. The last two
        never come without the first."""
        limited, moved = self.p(0.45), self.p(0.3)
        if not (limited or moved or self.p(0.5)):
            return ""
        outputs: list[Col] = [("", c, ty) for c, ty in cols]
        if self.p(0.1):
            out = " ORDER BY ALL" + self.pick(["", " DESC"])
        else:
            out = f" ORDER BY {self.order(scope or outputs, len(cols))}"
        offset = f" OFFSET {self.pick([0, 1, 2])}{self.pick(['', '', ' ROWS'])}" if moved else ""
        count = self.draw(["1", "2", "3"], ["(1 + 1)", "0", "50%", "ALL", "NULL", "(SELECT 2)"])
        if limited and self.p(0.1):
            return f"{out}{offset} FETCH FIRST 2 ROWS ONLY"
        limit = f" LIMIT {count}" if limited else ""
        return out + (limit + offset if self.p(0.85) else offset + limit)

    def grouped(self, scope: list[Col], types: Sequence[Type]) -> tuple[list[str], str]:
        """The items and the clauses of a grouped query."""
        kinds = self.types(scope, "is")
        keys = {self.pick(kinds): "" for _ in range(self.pick([0, 1, 2]))}
        for ty in list(keys):
            key = self.expr(scope, ty, self.pick([0, 0, 1]), False)
            if any(re.search(rf"(?<!\w){re.escape(c[1])}(?!\w)", key) for c in scope):
                keys[ty] = key
            else:
                del keys[ty]
        items = [
            keys[ty] if ty in keys and self.p(0.5) else self.aggregate(scope, ty) for ty in types
        ]
        clause, listed = "", ", ".join(keys.values())
        places = [str(items.index(k) + 1) for k in keys.values() if k in items]
        if keys:
            forms = [listed] * 4 + [f"ROLLUP ({listed})", f"CUBE ({listed})"]
            forms += [f"GROUPING SETS (({listed}), ())"]
            if len(places) == len(keys):
                forms += ["ALL", ", ".join(places)]
            clause = f" GROUP BY {self.pick(forms)}"
        if self.p(0.3):
            op = self.pick([">", "<=", "<>"])
            clause += f" HAVING {self.aggregate(scope, 'i')} {op} {self.rng.randint(0, 3)}"
        return items, clause

    def star(self, scope: list[Col]) -> tuple[str, list[Out]]:
        """A `*` with or without its modifiers."""
        cols = [(c, ty) for _, c, ty in scope]
        rel, name, ty = self.pick(scope)
        kind = self.pick(["*", "relation", "exclude", "replace", "rename"])
        if kind == "relation" and rel:
            return f"{rel}.*", [(c, t) for r, c, t in scope if r == rel]
        if kind == "exclude" and len(scope) > 1:
            return f"* EXCLUDE ({name})", [c for c in cols if c[0] != name]
        if kind == "replace":
            return f"* REPLACE ({self.expr(scope, ty, 1, False)} AS {name})", cols
        if kind == "rename":
            new = self.name("o")
            return f"* RENAME ({name} AS {new})", [(new if c == name else c, t) for c, t in cols]
        return "*", cols

    def select(
        self,
        depth: int,
        outer: Sequence[Col],
        ctes: Sequence[tuple[str, list[Out]]],
        want: Sequence[Type] | None,
    ) -> tuple[str, list[Out], list[Col]]:
        """A `SELECT`, its columns, and what its `ORDER BY` may name besides."""
        source, scope = self.joined(depth, ctes)
        reads = [*scope, *outer]
        where = f" WHERE {self.expr(reads, 'b')}" if self.p(0.45) else ""
        drawn = self.types(scope, "iiis")
        types = want or [self.pick(drawn) for _ in range(self.rng.randint(1, 3))]
        outs: list[Out] = [(self.name("o"), ty) for ty in types]
        names = [c[1] for c in scope]
        distinct, below = "", list(scope)
        if self.p(0.28):
            items, clauses = self.grouped(scope, types)
            below = []
        else:
            clauses, named = "", []
            if self.p(0.15):
                named = [self.name("w")]
                part = f"PARTITION BY {self.expr(scope, 'i', 0, False)} " if self.p(0.6) else ""
                clauses += f" WINDOW {named[0]} AS ({part}ORDER BY {self.order(scope)})"
            items = []
            for i, ty in enumerate(types):
                earlier = [c for c, t in outs[:i] if t == ty]
                if earlier and self.p(0.12):
                    items.append(earlier[0] + (" || 'k'" if ty == "s" else " + 1"))
                elif ty == "i" and self.p(0.6 if named else 0.2):
                    items.append(self.window(scope, named))
                else:
                    items.append(self.expr(reads, ty))
            if self.p(0.1):
                op = self.pick(["=", "<=", ">"])
                clauses += f" QUALIFY {self.window(scope, named)} {op} {self.pick([1, 2])}"
            if self.p(0.12):
                distinct, below = "DISTINCT ", []
        listed = [
            f"{x} {self.pick(['AS ', 'AS ', ''])}{c}" if self.p(0.92) else f"{c}: {x}"
            for x, (c, _) in zip(items, outs, strict=True)
        ]
        if below and not want and len(set(names)) == len(names) and self.p(0.25):
            text, outs = self.star(scope)
            listed = [text]
        chosen = f"SELECT {distinct}{', '.join(listed)}"
        head = f"FROM {source} {chosen}" if self.p(0.06) else f"{chosen} FROM {source}"
        return f"{head}{where}{clauses}", outs, below

    def with_(
        self, depth: int, ctes: list[tuple[str, list[Out]]]
    ) -> tuple[str, list[tuple[str, list[Out]]]]:
        texts = []
        for _ in range(self.pick([1, 1, 2])):
            query, cols = self.query(depth - 1, ctes=ctes)
            name = self.name("w") if self.p(0.9) else self.table()
            head = name
            if cols and self.p(0.3):
                new = [self.name("k") for _ in range(self.rng.randint(1, len(cols)))]
                cols = [(new[i] if i < len(new) else c, ty) for i, (c, ty) in enumerate(cols)]
                head = f"{name}({', '.join(new)})"
            how = self.pick(["", "", "MATERIALIZED ", "NOT MATERIALIZED "])
            texts.append(f"{head} AS {how}({query})")
            # One that takes a table's name is written, and not read by it here.
            if name not in self.tables:
                ctes = [*ctes, (name, cols)]
        return f"WITH {', '.join(texts)} ", ctes

    def query(
        self,
        depth: int,
        outer: Sequence[Col] = (),
        ctes: Sequence[tuple[str, list[Out]]] = (),
        want: Sequence[Type] | None = None,
    ) -> tuple[str, list[Out]]:
        top, self.top = self.top, False
        known, first = list(ctes), ""
        if depth > 0 and self.p(0.16):
            first, known = self.with_(depth, known)
        kind = self.rng.random()
        plain = not want and (self.odd or not top)
        if depth > 0 and kind < 0.24:
            text, cols = self.operand(depth - 1, outer, known, want)
            for _ in range(self.pick([1, 1, 2])):
                right, _cols = self.operand(depth - 1, outer, known, [ty for _, ty in cols])
                text += f" {self.draw(SET_OPERATIONS, ['UNION ALL BY NAME'])} {right}"
            text += self.tail(cols)
        elif plain and kind < 0.3:
            cols = [("col0", "i"), ("col1", "s")]
            text = "VALUES (1, 'x'), (2, 'y'), (3, NULL)" + (self.tail(cols) if self.odd else "")
        elif plain and kind < 0.34:
            name = self.table()
            cols = self.tables[name]
            text = f"{self.pick(['TABLE', 'FROM'])} {name}" + self.tail(cols)
        else:
            text, cols, below = self.select(depth, outer, known, want)
            tail = self.tail(cols, below if self.p(0.4) else ())
            if tail and below and self.odd and text.startswith("SELECT ") and self.p(0.25):
                # Which row it keeps is the sort's to say.
                text = f"SELECT DISTINCT ON ({self.total(below)[0]}) {text[7:]}"
            text += tail
        text = first + text
        while self.p(0.1) and (self.odd or not top):
            text = f"({text})" + (self.tail(cols) if self.odd else "")
        if self.p(0.02):
            text = text.replace(" ", " /* LIMIT 1 */ ", 1)
        return text, list(cols)

    def operand(
        self,
        depth: int,
        outer: Sequence[Col],
        ctes: Sequence[tuple[str, list[Out]]],
        want: Sequence[Type] | None,
    ) -> tuple[str, list[Out]]:
        if self.p(0.4):
            text, cols = self.query(depth, outer, ctes, want)
            return f"({text})", cols
        text, cols, _ = self.select(depth, outer, ctes, want)
        return text, cols


LIKES = ("'x%'", "'_'", "'%'")
#: The first two are allowed with several sort keys, whatever the unit.
FRAMES = (
    "BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING",
    "UNBOUNDED PRECEDING",
    "BETWEEN 1 PRECEDING AND CURRENT ROW",
    "BETWEEN CURRENT ROW AND 1 FOLLOWING",
)
SET_OPERATIONS = (
    "UNION ALL",
    "UNION ALL",
    "UNION",
    "UNION DISTINCT",
    "INTERSECT",
    "INTERSECT ALL",
    "EXCEPT",
    "EXCEPT ALL",
)


def reads(query: str, name: str) -> bool:
    """Whether the query may name the table or column."""
    return re.search(rf"(?<!\w){re.escape(untidy.quoted(name))}(?!\w)", query) is not None


def fold(name: str) -> str:
    """The name without its quotes and case: DuckDB takes two that fold alike for one."""
    return (name[1:-1] if name.startswith('"') else name).lower()


def pair(rng: random.Random) -> list[untidy.Table]:
    """The untidy tables of the next queries: the second shares columns with the first."""
    first = untidy.draw(rng)
    return [first, untidy.beside(rng, first)]


def draw(rng: random.Random, tables: Sequence[untidy.Table]) -> str:
    """A query over the two tidy tables and `tables`."""
    return Grammar(rng, tables).query(rng.choice([0, 1, 1, 2]))[0]


# --- the comparison -------------------------------------------------------------------


def kind_of(ty: pa.DataType) -> str:
    """A column's type as far as the two must agree: DuckDB's `sum` of a BIGINT is
    a HUGEINT, sverify's a BIGINT."""
    if pa.types.is_integer(ty) or pa.types.is_decimal(ty):
        return "number"
    if pa.types.is_floating(ty):
        return "float"
    if pa.types.is_dictionary(ty) or pa.types.is_string(ty) or pa.types.is_large_string(ty):
        return "text"
    if pa.types.is_timestamp(ty):
        return "instant" if ty.tz else "timestamp"
    if pa.types.is_time(ty):  # in microseconds or nanoseconds, by the engine
        return "time"
    if pa.types.is_nested(ty):
        return "nested"
    # DuckDB gives a bare NULL no type, and sverify an integer's.
    return "any" if pa.types.is_null(ty) else str(ty)


Result = tuple[list[tuple[str, str]], list[tuple[str, ...]]]


def result(tab: pa.Table) -> Result:
    """The columns, by name and kind, and the rows as text."""
    cols = [(f.name.lower(), kind_of(f.type)) for f in tab.schema]
    values = [listed(tab.column(i)) for i in range(tab.num_columns)]
    return cols, [tuple(map(shown, row)) for row in zip(*values, strict=True)]


def listed(column: pa.ChunkedArray) -> list[Any]:
    """The values; a date or timestamp past Python's years as its number."""
    try:
        return column.to_pylist()
    except (OverflowError, ValueError):
        if pa.types.is_timestamp(column.type):
            column = column.cast(pa.timestamp("us", column.type.tz), safe=False)
        return column.cast(
            pa.int32() if pa.types.is_date32(column.type) else pa.int64()
        ).to_pylist()


def shown(x: Any) -> str:
    """A value as text: a double to 12 digits, since a sum's last ones depend on the order of
    its rows (float32 arithmetic differs from the eighth on), a decimal without its zeros."""
    if isinstance(x, float):
        return f"{x + 0.0:.12g}"
    return f"{x.normalize():f}" if isinstance(x, Decimal) else str(x)


def ends_ordered(query: str) -> bool:
    """Whether the outermost query has an `ORDER BY`."""
    outer = query
    while (inner := re.sub(r"\([^()]*\)", "", outer)) != outer:
        outer = inner
    return "ORDER BY" in outer


def differs(want: Result, got: Result, ordered: bool) -> str | None:
    """What sverify's result has wrong, or None."""
    if sorted(want[1]) != sorted(got[1]):
        return "wrong rows"
    if [name for name, _ in want[0]] != [name for name, _ in got[0]]:
        return "wrong names"
    if any(a != b and a != "any" for (_, a), (_, b) in zip(want[0], got[0], strict=True)):
        return "wrong types"
    return "wrong order" if ordered and want[1] != got[1] else None


class Databases:
    """DuckDB's own answer for each data set, on three orders of its rows, and sverify's on
    `engine`."""

    def __init__(self, tables: Sequence[untidy.Table], engine: str = "duckdb") -> None:
        self.engine = engine
        utc: dict[str, Any] = {"TimeZone": "UTC"}  # an instant's zone in a result is the session's
        self.duckdb = [[duckdb.connect(config=utc) for order in range(3)] for data in DATA]
        # Polars and Spark read the tables from these as well.
        self.sverify = [sv.connect("duckdb") for data in DATA]
        for i, data in enumerate(DATA):
            for tidy in data.values():
                self.store(i, tidy)
        self.use(tables)

    def store(self, data: int, table: untidy.Table) -> None:
        """Store `table` in the data set, its rows in another order in each DuckDB, and give
        sverify the same as Arrow holds it: an ENUM as text. One with a
        type of its own is only read where it is stored (`to_sql`)."""
        for order, con in enumerate(self.duckdb[data]):
            table.create(con, random.Random(order).sample(table.rows, len(table.rows)))
        if table.foreign:
            return
        stored = self.duckdb[data][0].execute(f"FROM {untidy.quoted(table.name)}")
        arrow: Any = stored.to_arrow_table()
        for i, field in enumerate(arrow.schema):
            if pa.types.is_dictionary(field.type):
                arrow = arrow.set_column(i, field.name, arrow.column(i).cast(pa.string()))
        self.sverify[data].put(untidy.key(table.name), arrow)

    def use(self, tables: Sequence[untidy.Table]) -> None:
        """Take other untidy tables; the second data set has the first of them empty, the
        third the second."""
        self.tables = tables
        for data in range(len(DATA)):
            for i, table in enumerate(tables):
                rows = table.rows if data != i + 1 else ()
                self.store(data, dataclasses.replace(table, rows=rows))
        named = {untidy.key(t.name): t for t in (*DATA[0].values(), *tables)}
        self.schemas = {key: dict(t.columns) for key, t in named.items()}
        self.requires = REQUIRES | {untidy.key(t.name): t.requires() for t in tables}

    def outcome(self, query: str, data: int) -> tuple[str, str]:
        """How the query fares on the data set: `right`, `refused` with sverify's
        construct, `invalid` where DuckDB rejects it, `open` where its result
        depends on the order of the input, `listed` where it differs and the report
        names a difference of the dialects, or a finding with its detail."""
        try:
            runs = [result(con.execute(query).to_arrow_table()) for con in self.duckdb[data]]
        except duckdb.Error as e:
            return "invalid", type(e).__name__
        want, ordered = runs[0], ends_ordered(query)
        if any(differs(want, run, ordered) for run in runs[1:]):
            return "open", ""
        try:
            report = sv.verify(
                query,
                tables=self.schemas,
                requires=self.requires,
                on_inferred="off",
                counterexamples=0,
            )
            proved = "" if report.verdict is sv.Verdict.PROVED else ", unproved"
            if proved and self.engine != "duckdb":
                return "refused", "not proved, so engines may differ"
            # Only a proved plan has SQL of its own to run.
            sql = report.to_sql("duckdb") if self.engine == "duckdb" and not proved else None
        except Exception as e:
            return self.stop(e, "verify")
        runs = {}
        if not any(t.foreign and reads(query, t.name) for t in self.tables):
            runs["run"] = lambda: report.run(
                self.sverify[data], self.engine, unverified=bool(proved)
            )
        if sql is not None:
            runs["to_sql"] = lambda: self.duckdb[data][0].execute(sql).to_arrow_table()
        ran = False
        for way, run in runs.items():
            try:
                got = result(run())
                ran = True
            except Exception as e:
                if proved and from_the_data(e):
                    continue
                return self.stop(e, way)
            if wrong := differs(want, got, ordered):
                if wrong == "wrong rows" and report.dialect_differences:
                    return "listed", report.dialect_differences[0].key
                return wrong, f"{way}{proved}: DuckDB {short(want)}, sverify {short(got)}"
        return ("right", "") if ran else ("refused", "at the run")

    def stop(self, e: Exception, way: str) -> tuple[str, str]:
        name = type(e).__name__
        # The data meets `REQUIRES`, so a proved plan has no precondition to stop on.
        if name in REFUSALS and not isinstance(e, PreconditionError):
            return "refused", str(getattr(e, "construct", None) or name)
        text = said(e) if "Caused by: " in str(e) else f"{name}: {e}"
        return "stops", f"{way}: raises {text[:300]}"


def from_the_data(e: Exception) -> bool:
    """Whether an unproved plan may stop on `e`: an issue its report names, met by the
    data (a precondition, one of sverify's checks, or DuckDB's own error for a value).
    Any other error, a `BinderException` say, is a bug whatever the verdict."""
    return (
        isinstance(e, PreconditionError | duckdb.ConversionException | duckdb.OutOfRangeException)
        or getattr(e, "issue", None) is not None
        or "sverify: " in str(e)
    )


def short(r: Result) -> str:
    return f"{r[0]} {r[1][:6]}{'…' if len(r[1]) > 6 else ''}"


#: The outcomes that are no finding, and those that compared results.
FINE = ("right", "refused", "invalid", "open", "listed")


# --- shortening -----------------------------------------------------------------------

_NAME = r'(?:\w+|"(?:[^"]|"")*")'
_TOKEN = re.compile(rf"/\*.*?\*/|'[^']*'|{_NAME}(?:\.{_NAME}|\.\*)?|::|<>|<=|>=|!=|==|\|\||\S")
_ENDS = {"LIMIT", "OFFSET", "FETCH", "ROWS", "RANGE", "UNION", "INTERSECT", "EXCEPT"}


def tokens(query: str) -> list[str]:
    """The query's tokens, each `ORDER BY` with its keys as one: a sort that loses
    a key has ties, and ties are no finding."""
    out: list[str] = []
    words = _TOKEN.findall(query)
    i = 0
    while i < len(words):
        if words[i] == "ORDER" and words[i + 1 : i + 2] == ["BY"]:
            depth, j = 0, i + 2
            while j < len(words) and depth >= 0 and not (depth == 0 and words[j] in _ENDS):
                depth += {"(": 1, ")": -1}.get(words[j], 0)
                j += depth >= 0
            out.append(" ".join(words[i:j]))
            i = j
        else:
            out.append(words[i])
            i += 1
    return out


def settled(words: Sequence[str]) -> bool:
    """Has every `LIMIT`, `OFFSET`, `DISTINCT ON`, window and `string_agg` its sort, in
    its own parentheses?"""
    levels = [(False, False)]  # of each open parenthesis: needs a sort, has one
    for i, w in enumerate([*words, ")"]):
        needs, sorted_ = levels[-1]
        if w == "(":
            window = words[i - 1] == "OVER" or words[max(i - 3, 0)] == "WINDOW"
            levels.append((i > 0 and (window or words[i - 1] == "string_agg"), False))
        elif w == ")":
            if needs and not sorted_:
                return False
            levels.pop()
            if not levels:
                return i == len(words)
        elif w == "DISTINCT" and words[i + 1 : i + 2] == ["ON"]:
            levels[-1] = (True, sorted_)
        elif w.startswith("ORDER BY"):
            levels[-1] = (needs, True)
        elif w in ("LIMIT", "OFFSET", "FETCH") and not sorted_:
            return False
    return False


def shrink(query: str, holds: Callable[[str], bool], seconds: float = 30) -> str:
    """A shorter query for which `holds` still does: pieces go while it does."""
    words, end = tokens(query), time.monotonic() + seconds
    size = max(1, len(words) // 2)
    while size and time.monotonic() < end:
        i, shorter = 0, False
        while i < len(words) and time.monotonic() < end:
            rest = words[:i] + words[i + size :]
            if rest and settled(rest) and holds(" ".join(rest)):
                words, shorter = rest, True
            else:
                i += max(1, size // 2)
        if size > 1 or not shorter:
            size //= 2
    return " ".join(words)


def renamed(query: str) -> str:
    """The query with the drawn names counted from one, so that two findings of one
    form have one signature."""
    names: dict[str, str] = {}

    def rename(m: re.Match) -> str:
        return names.setdefault(m[0], f"{m[1]}{1 + sum(n[0] == m[1] for n in names.values())}")

    return re.sub(r"\b([okrsw])\d+\b", rename, query)


def cause(detail: str) -> str:
    """What a stop's message says without names, numbers and texts: with an odd table, one
    bug stops every query over it. Only its first line: DuckDB quotes the query below."""
    first = detail.split("\n")[0]
    return re.sub(r"""'[^']*'|"[^"]*"|[\w.$]*[\d$][\w.$]*""", "_", first)[:120]


# --- the search -----------------------------------------------------------------------


def outcome(databases: Databases, query: str, data: int) -> tuple[str, str]:
    """`Databases.outcome` within `LIMIT` seconds, else `hangs`. A call that can't be
    interrupted ends the process, after it prints the query."""
    budget = Budget(LIMIT, lambda: print(f"hangs in a native call, data {data}: {query}"))
    got = "hangs", ""
    try:
        with budget.armed():
            got = databases.outcome(query, data)
    except BudgetExceeded:
        pass
    # An engine may turn the interruption into an error of its own.
    return ("hangs", f"takes over {LIMIT:g} s") if budget.exceeded else got


def search(
    budget: float, seed: int = 0, queries: int | None = None, engine: str = "duckdb"
) -> tuple[list[dict[str, Any]], Counter[str], Counter[str]]:
    """The findings within `budget` seconds (and `queries` queries), one for each
    form and kind, and of the stops one for each `cause`; how often each outcome came; and
    what was refused."""
    rng = random.Random(seed)
    tables = pair(rng)
    databases = Databases(tables, engine)
    found: dict[tuple[str, str], dict[str, Any]] = {}
    counts: Counter[str] = Counter()
    refused: Counter[str] = Counter()
    causes: set[str] = set()
    deadline = time.monotonic() + budget
    spare = budget / 4  # for shortening: a night with many findings goes on searching
    while time.monotonic() < deadline and (queries is None or counts.total() < queries):
        if counts.total() % QUERIES == QUERIES - 1:
            databases.use(tables := pair(rng))
        query, data = draw(rng, tables), rng.randrange(len(DATA))
        kind, detail = outcome(databases, query, data)
        counts[kind] += 1
        if kind == "refused":
            refused[detail] += 1
        if kind in FINE or (kind == "stops" and cause(detail) in causes):
            continue
        causes.add(cause(detail))
        # DuckDB's fatal errors end every connection of the process, sverify's own too, and
        # an engine that hung may not answer again.
        fatal = kind == "hangs" or "FatalException" in detail or "InternalException" in detail
        began = time.monotonic()
        least = (
            query
            if fatal
            else shrink(
                query, lambda q, k=kind, d=data: outcome(databases, q, d)[0] == k, min(spare, 30)
            )
        )
        spare -= time.monotonic() - began
        # The shortened query's own detail, if it still fares so.
        again, why = (kind, detail) if fatal else outcome(databases, least, data)
        f = {
            "oracle": kind,
            "sql": renamed(least),
            "detail": why if again == kind else detail,
            "query": query,
            "data": data,
            "tables": [table.record() for table in tables],
            "seed": seed,
            "engine": engine,
        }
        if (f["sql"], kind) not in found:
            print(json.dumps(f), flush=True)
        found.setdefault((f["sql"], kind), f)
        if fatal:
            break
    if sparse := too_few(counts):
        f = {"oracle": "sparse", "sql": "every query", "detail": sparse, "seed": seed}
        found[f["sql"], "sparse"] = f
    return list(found.values()), counts, refused


def compared(counts: Counter[str]) -> int:
    return sum(
        n for kind, n in counts.items() if kind not in ("refused", "invalid", "open", "listed")
    )


def too_few(counts: Counter[str]) -> str | None:
    """Why the search compared too few queries, if it did."""
    ran = counts.total() - counts["invalid"]
    if ran < ENOUGH or compared(counts) >= FLOOR * ran:
        return None
    return f"compared {compared(counts)} of the {ran} queries DuckDB runs, under {FLOOR:.0%}"


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--budget", type=float, default=60.0, help="seconds (default 60)")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--engine", choices=ENGINES, default="duckdb", help="what sverify runs on")
    parser.add_argument("--json", type=Path, help="also write the findings here")
    parser.add_argument("--counts", type=Path, help="also write the outcomes' counts here")
    parser.add_argument("--replay", type=Path, help="run a recorded finding again; 1 if it recurs")
    args = parser.parse_args(argv)
    warnings.simplefilter("ignore")
    if args.replay:
        record = json.loads(args.replay.read_text())
        if record["oracle"] == "sparse":
            raise SystemExit("a search with too few comparisons has no query to replay: run it")
        tables = [untidy.Table.read(table) for table in record["tables"]]
        databases = Databases(tables, record["engine"])
        kind, detail = outcome(databases, record["sql"], record["data"])
        print(kind, detail)
        raise SystemExit(kind == record["oracle"])
    found, counts, refused = search(args.budget, args.seed, engine=args.engine)
    if args.json:
        args.json.write_text(json.dumps(found, indent=1))
    if args.counts:
        total: Counts = {
            "cases": counts.total(),
            "compared": compared(counts) - counts["stops"],
            "broken": counts["stops"],
            "covers": covers(args.engine),
        }
        args.counts.write_text(json.dumps(total))
    print(f"{counts.total()} queries, {compared(counts)} compared: {dict(counts.most_common())}")
    print(f"refused: {dict(refused.most_common(20))}")
    print(f"{len(found)} distinct finding(s)")
    print(f"covers: {covers(args.engine)}")


if __name__ == "__main__":
    main()
