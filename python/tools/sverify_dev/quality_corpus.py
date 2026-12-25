"""A fixed set of random queries, to compare how often sverify's versions are wrong.

The set is drawn once, from fixed seeds, and stored as text with its data and DuckDB's own
answers, so that every version gets the same queries; `quality_run` runs a version over
it. No version of sverify takes part in the choice: a query is left out only where DuckDB
rejects it, or where DuckDB's own answer depends on the order of its input.

It has two halves, reported apart. `known` is what `sql_fuzz` draws, whose finds have been
fixed since, so it favours a newer version. `wide` draws the kinds of #5542 that no search had
before: NaN and infinities, HUGEINT and unsigned integers, windows over doubles, dates,
times and timestamps.
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import json
import random
import subprocess
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa

from sverify_dev import sql_fuzz as fuzz
from sverify_dev.sql_fuzz import Col, Out, Type

NAN, INF = float("nan"), float("inf")
D, P, T = dt.date, dt.datetime, dt.time

#: The types of `wide`, beside those of `sql_fuzz.Type`: `d` a date, `p` a timestamp, `t` a
#: time, `h` a HUGEINT, `z` an unsigned integer.
TABLES: dict[str, list[Out]] = {
    "days": [("k", "i"), ("da", "d"), ("ts", "p"), ("tm", "t")],
    "huge": [("k", "i"), ("hs", "h"), ("hb", "h")],
    "odds": [("k", "i"), ("x", "r"), ("f", "f")],
    "reals": [("k", "i"), ("y", "r"), ("z", "r"), ("e", "s")],
    "nats": [("k", "i"), ("ub", "z"), ("ui", "z")],
}
SCHEMAS = {
    "days": {"k": "int32", "da": "date", "ts": "timestamp", "tm": "time"},
    "huge": {"k": "int32", "hs": "HUGEINT", "hb": "HUGEINT"},
    "odds": {"k": "int32", "x": "float64", "f": "float32"},
    "reals": {"k": "int64", "y": "float64", "z": "float64", "e": "string"},
    "nats": {"k": "int32", "ub": "uint8", "ui": "uint32"},
}
_K = "k IS NULL OR k BETWEEN 0 AND 100"
#: `odds` and the large HUGEINT have no bounds: they are there for the values at the edge.
REQUIRES = {
    "days": [
        _K,
        "da IS NULL OR da BETWEEN DATE '1900-01-01' AND DATE '2200-01-01'",
        "ts IS NULL OR ts BETWEEN TIMESTAMP '1900-01-01' AND TIMESTAMP '2200-01-01'",
    ],
    "huge": [_K, "hs IS NULL OR hs BETWEEN 0 AND 100"],
    "odds": [_K],
    "reals": [
        _K,
        "y IS NULL OR y BETWEEN 0 AND 100",
        "z IS NULL OR z BETWEEN -100 AND 100",
    ],
    # `nats` has none: a condition on a table with a refused column stops every query.
}
DUCKDB = {
    "int8": "TINYINT",
    "int16": "SMALLINT",
    "int32": "INTEGER",
    "int64": "BIGINT",
    "float32": "FLOAT",
    "float64": "DOUBLE",
    "string": "VARCHAR",
    "decimal(8, 2)": "DECIMAL(8, 2)",
    "date": "DATE",
    "timestamp": "TIMESTAMP",
    "time": "TIME",
    "HUGEINT": "HUGEINT",
    "uint8": "UTINYINT",
    "uint32": "UINTEGER",
}
_BIG = 2**63
DATA: list[dict[str, list[tuple]]] = [
    {
        "days": [
            (1, D(2024, 1, 31), P(2024, 1, 31, 23, 59, 59, 999999), T(23, 59, 59, 999999)),
            (2, D(2024, 2, 29), P(2024, 2, 29), T(0, 0)),
            (2, D(1969, 12, 31), P(1969, 12, 31, 23, 59, 59, 500000), T(12, 30)),
            (3, D(2023, 12, 31), P(2024, 1, 1, 0, 0, 0, 1), None),
            (None, None, P(1900, 3, 1, 6), T(0, 0, 0, 1)),
            (5, D(2000, 2, 28), None, T(12, 30)),
        ],
        "huge": [
            (1, 1, _BIG),
            (2, 100, -_BIG - 1),
            (2, 0, 10**37),
            (3, None, -(10**37)),
            (None, 7, 5),
            (5, 7, None),
        ],
        "odds": [
            (1, NAN, NAN),
            (2, INF, -INF),
            (2, -INF, INF),
            (3, -0.0, 0.0),
            (3, 0.0, -0.0),
            (4, 0.1, 0.1),
            (4, 1e308, 3e38),
            (None, 5e-324, 1e-45),
            (5, None, None),
            (6, 2.0**53 + 2, 16777216.0),
        ],
        "reals": [
            (1, 0.1, -0.1, "x"),
            (2, 0.2, 99.9, "y"),
            (2, 0.3, 1 / 3, "x"),
            (3, 100.0, -100.0, None),
            (None, 2.5, 0.5, "y"),
            (5, None, 1.5, "z"),
            (7, 1e-9, -2.5, "z"),
        ],
        "nats": [(1, 255, 2**32 - 1), (2, 0, 0), (2, 7, 7), (None, None, 1), (5, 128, None)],
    },
    {"days": [], "huge": [], "odds": [(1, NAN, 1.5)], "reals": [], "nats": []},
    {
        "days": [(1, D(2024, 12, 30), P(2024, 12, 30, 1, 2, 3), T(1, 2, 3))],
        "huge": [(1, 3, 2**64)],
        "odds": [(1, INF, INF), (2, INF, NAN)],
        "reals": [(1, 0.7, 0.1, "x"), (1, 0.7, 0.1, "x"), (2, 0.1, 0.2, None)],
        "nats": [(1, 200, 3_000_000_000)],
    },
]
UNITS = ("year", "quarter", "month", "week", "day", "hour", "minute")
PARTS = ("year", "month", "day", "dow", "isodow", "week", "quarter", "doy")


class Wide(fuzz.Grammar):
    """`Grammar` over `TABLES`, with the functions and windows of their types."""

    tables = TABLES
    windowed = "irdph"
    keyed = "issdpr"

    def types(self, scope: Any, often: str) -> str:
        own = [c[2] for c in scope if c[2] in "rfdpthz"]
        return often + "".join(own[: 2 * len(often)])

    def more(self, ty: Type) -> str:
        return {"p": " + INTERVAL 1 DAY", "t": ""}.get(ty, super().more(ty))

    def literal(self, ty: Type) -> str:
        own = {
            "d": ["DATE '2024-02-29'", "DATE '1970-01-01'", "'2024-01-31'::DATE", "NULL::DATE"],
            "p": ["TIMESTAMP '2024-01-31 23:59:59'", "TIMESTAMP '1969-12-31'", "NULL::TIMESTAMP"],
            "t": ["TIME '12:30:00'", "TIME '00:00:00'", "NULL::TIME"],
            "h": ["1::HUGEINT", "9223372036854775808", "NULL::HUGEINT"],
            "z": ["1::UTINYINT", "NULL::UINTEGER"],
        }
        if ty in own:
            return self.pick(own[ty])
        if ty == "r" and self.p(0.2):
            return self.pick(["'nan'::DOUBLE", "'inf'::DOUBLE", "'-inf'::DOUBLE", "-0.0::DOUBLE"])
        return super().literal(ty)

    def expr(self, scope: Sequence[Col], ty: Type, depth: int = 2, sub: bool = True) -> str:
        if ty not in "dpthz" or depth <= 0 or self.p(0.35):
            if ty in "dpthz":
                return (self.column(scope, ty) if self.p(0.85) else None) or self.literal(ty)
            return super().expr(scope, ty, depth, sub)

        def e(other: Type | None = None) -> str:
            return self.expr(scope, other or ty, depth - 1, sub)

        either: list[Callable[[], str]] = [
            lambda: f"CASE WHEN {e('b')} THEN {e()} ELSE {e()} END",
            lambda: f"coalesce({e()}, {e()})",
            lambda: f"if({e('b')}, {e()}, {e()})",
            lambda: f"nullif({e()}, {e()})",
            lambda: f"{self.pick(['greatest', 'least'])}({e()}, {e()})",
        ]
        n = self.pick(["1", "2", "13", "-1", "30"])
        own: dict[Type, list[Callable[[], str]]] = {
            "d": [
                lambda: f"{e()} {self.pick('+-')} {self.pick([1, 7, 31])}",
                lambda: f"({e('p')})::DATE",
                lambda: f"CAST({e()} + INTERVAL {n} {self.pick(['MONTH', 'DAY', 'YEAR'])} AS DATE)",
                lambda: f"last_day({e()})",
                lambda: f"date_trunc('{self.pick(UNITS[:5])}', {e()})::DATE",
            ],
            "p": [
                lambda: f"({e('d')})::TIMESTAMP",
                lambda: f"{e()} + INTERVAL {n} {self.pick(['MONTH', 'DAY', 'HOUR', 'SECOND'])}",
                lambda: f"date_trunc('{self.pick(UNITS)}', {e()})",
                lambda: f"{e('d')} + INTERVAL {n} {self.pick(['MONTH', 'DAY', 'HOUR'])}",
            ],
            "t": [lambda: f"({e('p')})::TIME"],
            "h": [
                lambda: f"{e()} {self.pick('+-*')} {e()}",
                lambda: f"({e('i')})::HUGEINT",
                lambda: f"abs({e()})",
                lambda: f"-({e()})",
            ],
            "z": [lambda: f"{e()} + {e()}", lambda: f"({e('i')})::UINTEGER"],
        }
        return self.pick([*either, *own[ty] * 2])()

    def has(self, scope: Sequence[Col], types: str) -> list[Type]:
        return [c[2] for c in scope if c[2] in types]

    def integer(self, e: Callable[..., str], scope: Sequence[Col], sub: bool) -> str:
        if not self.p(0.45) or not (kinds := self.has(scope, "dpthrz")):
            return super().integer(e, scope, sub)
        ty = self.pick(kinds)
        if ty in "hzr":
            return f"({e(ty)})::BIGINT"
        if ty == "t":
            return f"{self.pick(['hour', 'minute', 'second'])}({e('t')})"
        return self.pick(
            [
                lambda: f"{self.pick(PARTS)}({e(ty)})",
                lambda: f"extract({self.pick(PARTS)} FROM {e(ty)})",
                lambda: f"date_diff('{self.pick(UNITS[:5])}', {e(ty)}, {e(ty)})",
                lambda: f"{e('d')} - {e('d')}",
            ]
        )()

    def real(self, e: Callable[..., str], scope: Sequence[Col], sub: bool) -> str:
        if self.p(0.6):
            return super().real(e, scope, sub)
        f = self.pick(["sqrt(abs({}))", "floor({})", "ceil({})", "round({}, 1)", "round({})"])
        return f.format(e())

    def text(self, e: Callable[..., str], scope: Sequence[Col], sub: bool) -> str:
        kinds = self.has(scope, "dpthr")
        if not kinds or self.p(0.6):
            return super().text(e, scope, sub)
        ty = self.pick(kinds)
        if ty in "dp" and self.p(0.4):
            return f"strftime({e(ty)}, '{self.pick(['%Y-%m', '%d.%m.%Y', '%H:%M:%S', '%j'])}')"
        return f"({e(ty)})::VARCHAR"

    def condition(self, e: Callable[..., str], scope: Sequence[Col], sub: bool) -> str:
        kinds = self.has(scope, "rdpthz")
        if not kinds or self.p(0.6):
            return super().condition(e, scope, sub)
        ty, no = self.pick(kinds), self.pick(["", "NOT "])
        forms = [
            lambda: f"{e(ty)} {self.pick(['=', '<>', '<', '<=', '>', '>='])} {e(ty)}",
            lambda: f"{e(ty)} IS {no}DISTINCT FROM {e(ty)}",
            lambda: f"{e(ty)} {no}BETWEEN {e(ty)} AND {e(ty)}",
            lambda: f"{e(ty)} {no}IN ({e(ty)}, {e(ty)})",
        ]
        if ty == "r":
            test = self.pick(["isnan", "isinf", "isfinite"])
            forms += [lambda: f"{no}{test}({e(ty)})"] * 2
        return self.pick(forms)()

    def aggregate(self, scope: Sequence[Col], ty: Type) -> str:
        if ty not in "rdpthz":
            return super().aggregate(scope, ty)
        x = self.expr(scope, ty, 1, False)
        more = {"r": ["sum", "avg", "stddev", "var_pop"], "h": ["sum"]}
        names = ["min", "max", *more.get(ty, [])]
        keep = f" FILTER (WHERE {self.expr(scope, 'b', 1, False)})" if self.p(0.3) else ""
        return f"{self.pick(names)}({x}){keep}"

    def window(self, scope: Sequence[Col], named: Sequence[str], ty: Type = "i") -> str:
        if ty == "i":
            return super().window(scope, named)
        x = self.expr(scope, ty, 1, False)
        calls = ["max({})", "min({})", "lag({})", "lead({})", "first_value({})", "last_value({})"]
        if ty in "rh":
            calls += ["sum({})", "sum({})"] + ["avg({})"] * 2 * (ty == "r")
        return f"{self.pick(calls).format(x)} {self.over(scope, named)}"


#: Of each half: its grammar, its tables and what verify is told about them.
HALVES: dict[str, dict[str, Any]] = {
    "known": {
        "grammar": fuzz.Grammar,
        "schemas": fuzz.SCHEMAS,
        "requires": fuzz.REQUIRES,
        "data": fuzz.DATA,
    },
    "wide": {"grammar": Wide, "schemas": SCHEMAS, "requires": REQUIRES, "data": DATA},
}


def connect(half: str, data: int, order: int) -> duckdb.DuckDBPyConnection:
    """DuckDB with a data set stored, its rows shuffled with the seed `order`."""
    con = duckdb.connect()
    for name, rows in HALVES[half]["data"][data].items():
        columns = HALVES[half]["schemas"][name]
        con.execute(
            f"CREATE TABLE {name} ({', '.join(f'{c} {DUCKDB[t]}' for c, t in columns.items())})"
        )
        if rows:
            marks = ", ".join(f"CAST(? AS {DUCKDB[t]})" for t in columns.values())
            con.executemany(
                f"INSERT INTO {name} VALUES ({marks})", random.Random(order).sample(rows, len(rows))
            )
    return con


def digest(tab: pa.Table) -> dict[str, Any]:
    """What a query's answer is compared by: columns, rows, and rows in their order."""
    cols, rows = fuzz.result(tab)

    def h(x: Any) -> str:
        return hashlib.sha256(json.dumps(x).encode()).hexdigest()[:16]

    return {"cols": cols, "rows": h(sorted(rows)), "order": h(rows), "n": len(rows)}


def draw(half: str, seed: int, queries: int) -> tuple[list[dict[str, Any]], Counter[str]]:
    """`queries` queries that DuckDB answers in one way, and why others were left out."""
    rng = random.Random(f"{half} {seed}")
    data = range(len(HALVES[half]["data"]))
    cons = [[connect(half, d, order) for order in range(3)] for d in data]
    out: list[dict[str, Any]] = []
    left: Counter[str] = Counter()
    seen: set[str] = set()
    while len(out) < queries:
        grammar = HALVES[half]["grammar"](rng)
        sql = grammar.query(rng.choice([0, 1, 1, 2]))[0]
        semantics = "duckdb" if half == "wide" and rng.random() < 0.3 else None
        if sql in seen:
            left["drawn before"] += 1
            continue
        seen.add(sql)
        ordered, want = fuzz.ends_ordered(sql), []
        try:
            for runs in cons:
                answers = [digest(con.execute(sql).to_arrow_table()) for con in runs]
                keys = ("cols", "rows", *["order"] * ordered)
                if any(a[k] != answers[0][k] for a in answers[1:] for k in keys):
                    break
                want.append(answers[0])
        except (duckdb.Error, pa.ArrowException, OverflowError, ValueError) as e:
            left[f"DuckDB: {type(e).__name__}"] += 1
            continue
        if len(want) < len(cons):
            left["the answer depends on the input's order"] += 1
            continue
        out.append(
            {
                "id": f"{half}-{seed}-{len(out)}",
                "sql": sql,
                "semantics": semantics,
                "ordered": ordered,
                "odd": grammar.odd,
                "want": want,
            }
        )
    return out, left


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("half", choices=HALVES)
    parser.add_argument("out", type=Path, help="the file to write, *.jsonl.gz")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--queries", type=int, required=True)
    args = parser.parse_args(argv)
    queries, left = draw(args.half, args.seed, args.queries)
    head = {
        "half": args.half,
        "seed": args.seed,
        "queries": len(queries),
        "left out": dict(left.most_common()),
        "duckdb": duckdb.__version__,
        "commit": subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=False
        ).stdout.strip(),
    }
    with gzip.open(args.out, "wt") as f:
        for line in (head, *queries):
            f.write(json.dumps(line) + "\n")
    print(json.dumps(head))


if __name__ == "__main__":
    main()
