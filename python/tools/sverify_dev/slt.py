"""Replay DuckDB's sqllogictests through sverify (epic #185).

Maintainer tooling (`sverify_dev`): not in the wheel, and not part of sverify's
API.

DuckDB's `test/sql/` holds about 4,800 `.test` files: queries with the
results, or the errors, DuckDB's developers expect. They are the first
evidence for a DuckDB engine profile. For each query in them this module
compares three results with the expected one:

* `duckdb`: DuckDB running the test's own SQL, a control. If it differs from
  the expected result, the test was written for another DuckDB version or
  the harness misreads it, and the query is `skipped`.
* `lean`: `Rel.eval` (via `substrait-check`) on the plan sverify's lift
  (`sverify.sql_lift`) writes for the query, DuckDB's SQL as it is with
  DuckDB's semantics, with the tables the test created inlined.
* `engine`: DuckDB running the plan Lean writes back out
  (`sverify.engines.run`).

and classifies the query:

* `agree`: Lean and the engine give the expected result (an expected error
  counts when they raise);
* `disagree`: Lean or the engine does not (`side` says which). Where Lean's
  `Rel.eval` gives rows and its verifier says the plan may raise (an
  overflow, a division by zero, a cast of a bad string), the query is
  `disagree` on Lean's side, with the warning as its `reason`: the plan is
  not proved, and sverify does not run it. Where the test expects an error,
  the warning is the reference raising, and Lean's side agrees;
* `refused`: sverify does not plan the query (the lift, the checker or
  `verify` refuses it);
* `skipped`: the test needs something the replay does not have (an
  extension, a setting, a second connection, a loop too long, …).

The lift reads DuckDB's default NULL order only: queries run under
`SET default_null_order` are skipped.

`fetch` checks out `test/sql` at the DuckDB version `uv.lock` pins
(sparse and shallow, into `~/.cache/sverify/duckdb-slt`); `parse` reads the
`.test` format; `replay_file` runs one file; `python -m sverify_dev.slt` replays
areas and writes a ledger per area (`engines/duckdb/replay/<area>.json`)
and a summary table (`engines/duckdb/facts/README.md`).
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import functools
import hashlib
import json
import math
import multiprocessing
import os
import re
import signal
import subprocess
import tempfile
import threading
import time
import tomllib
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation
from multiprocessing import connection as mp_connection
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any, cast

import duckdb
import pyarrow as pa

from sverify_dev import _git, generated, replay_ledger
from sverify_duckdb.declared import refuse_unmodelled

REPO = Path(__file__).resolve().parents[3]
CACHE = Path(os.environ.get("SVERIFY_SLT_CACHE", Path.home() / ".cache" / "sverify" / "duckdb-slt"))
REPLAY_DIR = REPO / "engines" / "duckdb" / "replay"
#: Where the committed ledgers' summary goes, beside the facts drawn from them.
FACTS_README = REPO / "engines" / "duckdb" / "facts" / "README.md"

#: The semantics the lift reads the queries under: DuckDB's, or (L2 of #1484,
#: `--semantics portable`) the reference's, where the replay checks that
#: the values agree with DuckDB's own or the reference raises. A worker
#: process reads it from the environment.
SEMANTICS_ENV = "SVERIFY_SLT_SEMANTICS"


#: The reason of a reference-mode agreement that only a `verify` issue gives.
STATIC = "static verify:"

#: The reason of an agreement where the written plan raised its own tagged
#: check of an assumption the report lists (`sverify_dev.checked`, #2162).
CHECKED = "checked:"


def semantics() -> str:
    return os.environ.get(SEMANTICS_ENV, "duckdb")


#: The one-row table a `SELECT` without `FROM` reads.
ONE = "__sverify_one"

#: Rows past which a query's tables, together, are not inlined into a plan
#: for Lean: data this size covers the semantics as well as more would, and
#: hundreds of thousands of rows make plans of tens of megabytes of JSON,
#: which take longer to parse than to evaluate (#357).
MAX_ROWS = 1000
#: Iterations past which a file's loops are not expanded.
MAX_ITERATIONS = 2000
#: Seconds DuckDB may spend on one statement.
TIMEOUT = 10.0


# --- fetching ----------------------------------------------------------------


def duckdb_version(lock: Path = REPO / "uv.lock") -> str:
    """The DuckDB version `uv.lock` pins (the installed one without a lock)."""
    if lock.exists():
        for pkg in tomllib.loads(lock.read_text(encoding="utf-8"))["package"]:
            if pkg["name"] == "duckdb":
                return pkg["version"]
    return duckdb.__version__


def fetch(version: str | None = None, cache: Path = CACHE) -> Path:
    """DuckDB's `test/sql` at `version` (default: `duckdb_version`), checked
    out sparse and shallow into `cache` on first use. Returns the directory
    holding `test/sql`."""
    version = version or duckdb_version()
    root = cache / f"v{version}"
    if not (root / "test" / "sql").is_dir():
        _git.sparse_clone("https://github.com/duckdb/duckdb", f"v{version}", root, "test/sql")
    return root


def source(version: str, cache: Path = CACHE) -> str:
    """Where the tests come from: the repository, tag and commit."""
    commit = _git.head(cache / f"v{version}")
    return f"duckdb/duckdb@v{version}" + (f" ({commit})" if commit else "")


def area_of(rel: str) -> str:
    """A test file's area: its directory under `test/sql`, one level deep, or
    two for the large `function` and `types`."""
    parts = Path(rel).parts
    depth = 2 if parts[0] in ("function", "types") and len(parts) > 2 else 1
    return "/".join(parts[:depth]) if len(parts) > 1 else "(root)"


# --- parsing -----------------------------------------------------------------


@dataclass
class Record:
    """One `statement` or `query` of a test file, with loops expanded."""

    kind: str
    """`statement` or `query`."""
    line: int
    sql: str
    expect: str
    """`ok`, `error`, `maybe` (statements) or `rows` (queries)."""
    types: str = ""
    """A query's column types, one letter each (`I`, `R`, `T`, …)."""
    sort: str = "nosort"
    """`nosort`, `rowsort` or `valuesort`."""
    expected: list[str] = field(default_factory=list)
    """A query's expected lines; a statement's expected error message."""
    connection: str | None = None
    skip: str | None = None
    """Why the replay does not run the record, if it does not."""


@dataclass
class TestFile:
    records: list[Record]
    skip: str | None = None
    """Why the whole file is skipped (an extension it requires, …)."""


#: `require` arguments the in-memory Python DuckDB meets.
REQUIRE_OK = {"skip_reload", "no_alternative_verify", "noforcestorage", "no_vector_verification"}

#: `foreach` tokens and the types they stand for.
SIGNED = ["tinyint", "smallint", "integer", "bigint", "hugeint"]
UNSIGNED = ["utinyint", "usmallint", "uinteger", "ubigint", "uhugeint"]
TOKENS = {
    "<signed>": SIGNED,
    "<unsigned>": UNSIGNED,
    "<integral>": SIGNED + UNSIGNED,
    "<numeric>": SIGNED + UNSIGNED + ["float", "double"],
}


def _blocks(lines: list[str]) -> Iterator[tuple[int, list[str]]]:
    """Blank-line separated blocks, with the 1-based line of their first line.
    Comment lines outside a block are dropped."""
    block: list[str] = []
    start = 0
    for i, raw in enumerate(lines, 1):
        line = raw.rstrip("\n").rstrip("\r")
        if not line.strip():
            if block:
                yield start, block
            block = []
            continue
        if not block and line.lstrip().startswith("#"):
            continue
        if not block:
            start = i
        block.append(line)
    if block:
        yield start, block


def _expand(items: list[tuple[int, list[str]]]) -> tuple[list[tuple[int, list[str]]], str | None]:
    """Unroll `loop`/`foreach`/`endloop` (and their concurrent variants,
    sequentially), substituting `${var}` and `{var}`."""
    out: list[tuple[int, list[str]]] = []
    budget = [MAX_ITERATIONS]

    def values(header: list[str]) -> list[list[str]]:
        if header[0] in ("loop", "concurrentloop"):
            var, lo, hi = header[1], int(header[2]), int(header[3])
            return [[var, str(k)] for k in range(lo, hi)]
        var = header[1]
        vals: list[str] = []
        for tok in header[2:]:
            vals += TOKENS.get(tok.lower(), [tok])
        return [[var, v] for v in vals]

    def subst(block: list[str], var: str, val: str) -> list[str]:
        names = var.split(",")
        vals = val.split(",") if "," in var else [val]
        res = []
        for line in block:
            for n, v in zip(names, vals, strict=False):
                line = line.replace("${" + n + "}", v).replace("{" + n + "}", v)
            res.append(line)
        return res

    def walk(i: int, env: list[tuple[str, str]]) -> int:
        while i < len(items):
            start, block = items[i]
            head = block[0].split()
            if head[0] in ("loop", "foreach", "concurrentloop", "concurrentforeach"):
                body_end = None
                for val in values(head):
                    budget[0] -= 1
                    if budget[0] < 0:
                        raise OverflowError("loops too long")
                    body_end = walk(i + 1, [*env, (val[0], val[1])])
                if body_end is None:  # an empty loop: find its end
                    body_end = walk_skip(i + 1)
                i = body_end + 1
                continue
            if head[0] == "endloop":
                return i
            for var, val in env:
                block = subst(block, var, val)
            out.append((start, block))
            i += 1
        return i

    def walk_skip(i: int) -> int:
        depth = 0
        while i < len(items):
            head = items[i][1][0].split()[0]
            if head in ("loop", "foreach", "concurrentloop", "concurrentforeach"):
                depth += 1
            elif head == "endloop":
                if depth == 0:
                    return i
                depth -= 1
            i += 1
        return i

    # `endloop` and the loop headers can share a block with nothing else, but
    # a block may also start with `endloop` followed by a record: split them.
    flat: list[tuple[int, list[str]]] = []
    for start, block in items:
        while block and block[0].split()[0] in (
            "loop",
            "foreach",
            "concurrentloop",
            "concurrentforeach",
            "endloop",
        ):
            flat.append((start, [block[0]]))
            block, start = block[1:], start + 1
        if block:
            flat.append((start, block))
    items[:] = flat
    try:
        walk(0, [])
    except OverflowError as e:
        return out, str(e)
    return out, None


def parse(text: str) -> TestFile:
    """The records of a `.test` file."""
    expanded, problem = _expand(list(_blocks(text.splitlines())))
    if problem:
        return TestFile([], skip=problem)
    records: list[Record] = []
    file_skip: str | None = None
    skipping = False
    for start, block in expanded:
        head = block[0].split()
        word = head[0]
        conditions: list[str] = []
        while word in ("onlyif", "skipif"):
            conditions.append(block[0])
            block, start = block[1:], start + 1
            if not block:
                break
            head = block[0].split()
            word = head[0]
        if not block:
            continue
        skip = None
        for cond in conditions:
            c = cond.split()
            if (c[0] == "onlyif") != (c[1] == "duckdb"):
                skip = cond
        if word == "require":
            if head[1] not in REQUIRE_OK and file_skip is None:
                file_skip = f"require {' '.join(head[1:])}"
            continue
        if word in ("require-env", "include", "unzip"):
            file_skip = file_skip or " ".join(head)
            continue
        if word == "mode":
            if head[1] == "skip":
                skipping = True
            elif head[1] == "unskip":
                skipping = False
            continue
        if word == "halt":
            break
        if word not in ("statement", "query"):
            # load, restart, reconnect, set, reset, sleep, tags, hash-threshold:
            # the replay runs in memory on one connection.
            continue
        body = block[1:]
        if "----" in body:
            k = body.index("----")
            sql_lines, expected = body[:k], body[k + 1 :]
        else:
            sql_lines, expected = body, []
        sql = "\n".join(sql_lines)
        if skipping:
            skip = skip or "mode skip"
        if word == "statement":
            expect = head[1] if len(head) > 1 else "ok"
            conn = head[2] if len(head) > 2 else None
            records.append(
                Record(
                    "statement", start, sql, expect, expected=expected, connection=conn, skip=skip
                )
            )
        else:
            types = head[1] if len(head) > 1 else ""
            sort = "nosort"
            conn = None
            for tok in head[2:]:
                if tok in ("nosort", "rowsort", "valuesort", "sort"):
                    sort = "rowsort" if tok == "sort" else tok
                elif tok.startswith("con"):
                    conn = tok
            records.append(Record("query", start, sql, "rows", types, sort, expected, conn, skip))
    return TestFile(records, file_skip)


# --- comparing -------------------------------------------------------------------


def _expected_values(rec: Record) -> list[str] | str:
    """The expected values in row order, or a hash line."""
    lines = rec.expected
    if len(lines) == 1 and re.fullmatch(r"\d+ values hashing to [0-9a-f]{32}", lines[0]):
        return lines[0]
    ncols = len(rec.types) or 1
    cells = [line.split("\t") for line in lines]
    if ncols > 1 and all(len(c) == 1 for c in cells) and len(cells) % ncols == 0:
        return [c[0] for c in cells]  # one value per line
    return [v for c in cells for v in c]


def _sorted(values: list[str], ncols: int, sort: str) -> list[str]:
    if sort == "valuesort":
        return sorted(values)
    if sort == "rowsort":
        rows = [values[i : i + ncols] for i in range(0, len(values), ncols)]
        return [v for r in sorted(rows) for v in r]
    return values


class Double(str):
    """A formatted value of a floating-point column (`Formatter.rows`), or of
    a column the record declares `R` (`matches`), which compares
    approximately: Lean prints doubles with six decimals."""

    __slots__ = ()


class Text(str):
    """A value of a column the record declares `T` (`matches`): it compares
    as text, also where it reads as a number."""

    __slots__ = ()


def _same_value(a: str, b: str) -> bool:
    """Whether two formatted values are the same: exactly, a boolean as its
    `0`/`1` too, approximately where either is a `Double` and exactly where
    either is `Text`. Other numbers compare by their exact value (`0.100` is
    `0.1`, as DuckDB's runner compares them in the column's type) (#3732)."""
    if a == b:
        return True
    bools = {"true": "1", "false": "0"}
    if bools.get(a.lower(), a) == bools.get(b.lower(), b):
        return True
    if isinstance(a, Text) or isinstance(b, Text):
        return False
    if not isinstance(a, Double) and not isinstance(b, Double):
        try:
            x, y = Decimal(a), Decimal(b)
        except InvalidOperation:
            return False
        return x.is_finite() and x == y
    try:
        x, y = float(a), float(b)
    except ValueError:
        return False
    if math.isnan(x) or math.isnan(y):
        return math.isnan(x) and math.isnan(y)
    # Lean prints doubles with six decimals.
    return x == y or math.isclose(x, y, rel_tol=1e-9, abs_tol=1e-6)


def _same_bag(a: list[list[str]], b: list[list[str]], ordered: bool) -> bool:
    if not ordered:
        a, b = sorted(a), sorted(b)
    return len(a) == len(b) and all(
        len(x) == len(y) and all(map(_same_value, x, y)) for x, y in zip(a, b, strict=True)
    )


def matches(rec: Record, got: list[list[str]], ordered: bool) -> bool:
    """Whether rows (as DuckDB's runner prints values) are the expected
    ones. Without an `ORDER BY`, rows compare as a bag even under `nosort`:
    the expected order is DuckDB's, which no plan promises."""
    ncols = len(rec.types) or 1
    sort = rec.sort if rec.sort != "nosort" or ordered else "rowsort"
    if any(len(r) != ncols for r in got):
        return False
    # A double stays one (`Formatter.rows`). A column the record declares `R`
    # compares as a double too, as DuckDB's runner does, whatever the result's
    # type (`SUM` of integers under `R`: `12` is `12.000000`), and one it
    # declares `T` as text.
    kinds = [{"R": Double, "T": Text}.get(t, str) for t in rec.types] or [str]
    cells = [(k, v) for row in got for k, v in zip(kinds, row, strict=True)]
    values = _sorted(
        [v if v == "NULL" or k is str or isinstance(v, Double) else k(v) for k, v in cells],
        ncols,
        sort,
    )
    expected = _expected_values(rec)
    if isinstance(expected, str):
        digest = hashlib.md5("".join(v + "\n" for v in values).encode()).hexdigest()
        return expected == f"{len(values)} values hashing to {digest}"
    expected = _sorted(expected, ncols, sort)
    return len(values) == len(expected) and all(map(_same_value, values, expected))


def _is_text(t: pa.DataType) -> bool:
    return pa.types.is_string(t) or pa.types.is_large_string(t)


class Formatter:
    """Values as DuckDB's sqllogictest runner prints them: cast to VARCHAR,
    NULL as `NULL`, the empty string as `(empty)`. A floating-point column's
    values are `Double`s, which compare approximately; a string column's are
    `Text`, which compares exactly (`'001'` is not `'1'`, #5278)."""

    def __init__(self) -> None:
        self.con = duckdb.connect()

    def rows(self, table: pa.Table) -> list[list[str]]:
        names = [f"c{i}" for i in range(table.num_columns)]
        table = table.rename_columns(names)
        if not names:
            return [[] for _ in range(table.num_rows)]
        self.con.register("__r", table)
        try:
            cols = ", ".join(f"CAST({n} AS VARCHAR)" for n in names)
            out = self.con.sql(f"SELECT {cols} FROM __r").fetchall()
        finally:
            self.con.unregister("__r")
        cell = [
            Double if pa.types.is_floating(t) else Text if _is_text(t) else str
            for t in table.schema.types
        ]
        return [
            [
                "NULL" if v is None else make((v or "(empty)").replace("\0", "\\0"))
                for make, v in zip(cell, r, strict=True)
            ]
            for r in out
        ]


# --- replaying ---------------------------------------------------------------------


@dataclass
class Result:
    file: str
    line: int
    sql: str
    expected: str
    duckdb: str
    lean: str
    engine: str
    cls: str
    side: str | None = None
    """For `disagree`: `lean`, `engine` or `both`."""
    reason: str | None = None


def _clip(s: str, n: int = 300) -> str:
    s = s.replace("\n", " ")
    return s if len(s) <= n else s[: n - 1] + "…"


def _show(rows: list[list[str]]) -> str:
    return _clip(json.dumps(rows))


def _error(e: BaseException) -> str:
    return "error: " + _clip(str(e).strip().splitlines()[0] if str(e).strip() else repr(e), 200)


#: DuckDB settings that change what a query means: queries run while one is
#: set are skipped, and so are those under `default_null_order` (`Replay.probe_lift`).
SEMANTIC = {
    "binary_as_string", "calendar", "current_dialect", "default_collation", "default_order",
    "dialect_compatibility_mode", "disable_timestamptz_casts", "error_on_division_by_zero",
    "ieee_floating_point_ops", "integer_division", "legacy_disable_null_type", "null_order",
    "old_implicit_casting", "order_by_non_integer_literal", "preserve_identifier_case",
    "regex_match_operator_semantics", "scalar_subquery_error_on_multiple_rows", "schema",
    "search_path", "sqlite_all_varchar", "timezone", "variable",
}  # fmt: skip

#: Statements after which a name no longer means what the lift takes it to:
#: a collation, a macro or function named like a builtin, a user type.
_REDEFINES = re.compile(
    r"\bCOLLATE\b|\bCREATE\s+(OR\s+REPLACE\s+)?(TEMP\w*\s+)?(MACRO|FUNCTION|TYPE)\b", re.I
)

_SETTING = re.compile(
    r"^\s*(SET|PRAGMA|RESET)\s+(?:(?:GLOBAL|SESSION|LOCAL)\s+)?(\w+)\s*(?:(?:=|TO)\s*(.*?))?\s*;?\s*$",
    re.I | re.S,
)

#: DuckDB's error when `max_execution_time` stops a query.
_TIME_LIMIT = re.compile(r"maximum execution time", re.I)

#: DuckDB errors from reading the query, not from running it.
_FRONTEND = tuple(
    f"error: {k} Error"
    for k in ("Binder", "Parser", "Catalog", "Not implemented", "Dependency", "Syntax")
)

#: DuckDB's 128-bit integer types, whose Arrow export can wrap (DD-5, #618).
_HUGE = re.compile(r"\bU?HUGEINT\b", re.I)

#: Lean's panics for rows it does not compute (`engines/duckdb/Sverify/DuckDB/Boxes.lean`,
#: `Text.lean`).
_NOT_EVALUATED = re.compile(r"not evaluated in Lean|is a black box Lean does not evaluate")

_PROBE = re.compile(r"^\s*(\(\s*)*(SELECT|WITH|VALUES|FROM|TABLE)\b", re.I)


_DML = re.compile(r"\b(INSERT|UPDATE|DELETE|MERGE)\b", re.I)


def _modifies(sql: str) -> str | None:
    """The statement that modifies data inside a query, such as an INSERT in
    a CTE (#318), or None."""
    import sqlglot as sg

    if not _DML.search(sql):
        return None  # most queries: no need to parse
    try:
        tree = sg.parse_one(sql, read="duckdb")
    except (sg.errors.SqlglotError, RecursionError):
        return None  # the lift says why, as for any query
    found = tree.find(sg.exp.Insert, sg.exp.Update, sg.exp.Delete, sg.exp.Merge)
    return None if found is None else found.key.upper()


class Replay:
    """One test file's replay: a DuckDB database holding the test's state,
    and a sverify connection that mirrors the tables a query reads."""

    def __init__(self, rel: str) -> None:
        from sverify.engine import connect

        self.rel = rel
        self.db = duckdb.connect()
        self.fmt = Formatter()
        self.con = connect("duckdb")
        self.con.put(ONE, pa.table({"__x": pa.array([0], pa.int64())}))
        self.version = 0
        self.synced: dict[str, int] = {}
        self.null_order = "nulls_last"
        self.settings: set[str] = set()

    def run(self, sql: str) -> duckdb.DuckDBPyRelation | None:
        timer = threading.Timer(TIMEOUT, self.db.interrupt)
        timer.start()
        try:
            return self.db.sql(sql)
        finally:
            timer.cancel()

    def arrow(self, sql: str) -> pa.Table:
        timer = threading.Timer(TIMEOUT, self.db.interrupt)
        timer.start()
        try:
            rel = self.db.sql(sql)
            return rel.to_arrow_table() if rel is not None else pa.table({})
        finally:
            timer.cancel()

    def sync(self, tables: Iterable[str], cap: int | None = MAX_ROWS) -> dict[str, list[tuple]]:
        """Mirror the DuckDB tables (and views, as tables) a query reads.
        Returns their rows, for inlining. Raises `OverflowError` past `cap`
        rows in all."""

        known = {
            r[0]
            for r in self.db.sql(
                "SELECT table_name FROM duckdb_tables() WHERE schema_name = 'main' "
                "UNION SELECT view_name FROM duckdb_views() "
                "WHERE schema_name = 'main' AND NOT internal"
            ).fetchall()
        }
        # DuckDB's identifiers are case-insensitive; the lift lowercases
        # unquoted ones.
        lower = {k.lower(): k for k in known}
        for name in list(self.con._arrow):
            if name != ONE and name.lower() not in lower:
                self.con.drop(name)  # dropped or renamed in DuckDB
                self.synced.pop(name, None)
        for ref in tables:
            if ref != ONE and (name := lower.get(ref.lower())) is not None:
                self.check_types(name)
        rows: dict[str, list[tuple]] = {}
        for ref in tables:
            name = lower.get(ref.lower())
            if ref == ONE or name is None:
                continue
            if self.synced.get(name) != self.version:
                table = self.arrow(f'SELECT * FROM "{name}"')
                if cap is not None and table.num_rows > cap:
                    n = table.num_rows
                    raise OverflowError(f"table {name} has {n} rows, more than {cap}")
                _check_midnight(name, table)
                for alias in {name, name.lower()}:
                    self.con.put(alias, table)
                self.synced[name] = self.version
            for alias in {name, name.lower()}:
                rows[alias] = _inline_rows(self.con._arrow[name])
        total = sum(len(rows[n]) for n in {lower[r.lower()] for r in tables if r.lower() in lower})
        if cap is not None and total > cap:
            raise OverflowError(f"the query reads {total} rows, more than {cap}")
        rows[ONE] = [(0,)]
        return rows

    def _offsets(self, name: str, col: str) -> bool:
        """Does the `TIMETZ` column `col` of `name` hold an offset but 0?"""
        q = '"' + col.replace('"', '""') + '"'
        sql = f"SELECT count(*) FROM \"{name}\" WHERE date_part('timezone', {q}) <> 0"
        return bool(self.db.sql(sql).fetchall()[0][0])

    def check_types(self, name: str) -> None:
        """Refuse a table with a column of a type sverify does not model
        (`sverify_duckdb.declared`: a `UUID` or `ENUM`, which Arrow exports as
        text, a `BIT`, a `BIGNUM`), a
        `TIMETZ` with an offset but 0, which Arrow drops, or whose `HUGEINT`
        or `UHUGEINT` values Arrow cannot hold (#618). DuckDB exports both
        as `decimal128(38, 0)` without a range check (DD-5): a value of 10^38
        or more is an invalid decimal, and a `UHUGEINT` of 2^127 or more
        arrives negative (the maximum as -1). Smaller values export exactly.
        A 128-bit integer inside a list or struct is refused whatever its
        value."""
        rel = self.db.sql(f'SELECT * FROM "{name}" LIMIT 0')
        refuse_unmodelled(rel.columns, rel.types, f" of {name}")
        limit = 10**38
        for col, t in zip(rel.columns, rel.types, strict=True):
            kind = str(t).upper()
            if "TIME WITH TIME ZONE" in kind and self._offsets(name, col):
                # Arrow exports a TIMETZ as a TIME without its offset: the
                # lift would order and compare wall clocks, which are the
                # instants only at offset 0.
                raise ValueError(
                    f"column {col} of {name} is {t} with offsets, which Arrow exports as TIME"
                )
            if not _HUGE.search(kind):
                continue
            q = '"' + col.replace('"', '""') + '"'
            if kind == "HUGEINT":
                out = f"{q} >= {limit} OR {q} <= -{limit}"
            elif kind == "UHUGEINT":
                out = f"{q} >= {limit}"
            else:
                out = "true"
            found = self.db.sql(f'SELECT count(*) FROM "{name}" WHERE {out}').fetchall()[0][0]
            if found:
                raise ValueError(
                    f"column {col} of {name} is {t} with values DuckDB's Arrow export "
                    "(decimal128(38, 0)) cannot hold (DD-5)"
                )

    def condense(
        self, rec: Record, tables: list[str]
    ) -> tuple[dict[str, list[tuple]], Callable[[Any, Any, bool], bool]]:
        """For a query reading more than `MAX_ROWS` rows: the first rows of
        each table, `MAX_ROWS` in all, mirrored in place of the full ones,
        and an outcome that compares with DuckDB's result on them (the eval check on
        less data) rather than with the test's, which was for the full ones."""

        full = self.sync(tables, cap=None)
        names = sorted({n for n in self.con._arrow if n != ONE and n in full})
        distinct = sorted({n.lower() for n in names})
        keep = max(1, MAX_ROWS // max(1, len(distinct)))
        con = duckdb.connect()
        for name in names:
            small = self.con._arrow[name].slice(0, keep)
            self.con.put(name, small)
            self.synced.pop(name, None)  # the next query mirrors the full table again
            con.register(name, small)
        rows = {name: _inline_rows(self.con._arrow[name]) for name in names}
        rows[ONE] = [(0,)]
        try:
            rel = con.sql(rec.sql)
            want, want_err = self.fmt.rows(rel.to_arrow_table() if rel else pa.table({})), None
        except Exception as e:  # noqa: BLE001 - DuckDB's error is a result
            want, want_err = None, _error(e)

        def outcome(got: Any, err: Any, ordered: bool) -> bool:
            if want_err is not None:
                return err is not None
            return err is None and _same_bag(got or [], want or [], ordered)

        return rows, outcome

    def statement(self, rec: Record) -> None:
        try:
            self.run(rec.sql)
            ok = True
        except duckdb.Error:
            ok = False
        self.version += 1
        if ok and _REDEFINES.search(rec.sql):
            self.settings.add("collation or macro")
        if ok and (m := _SETTING.match(rec.sql)):
            verb, name, value = m.group(1).upper(), m.group(2).lower(), (m.group(3) or "")
            value = value.strip().strip("'\"").lower()
            if name == "default_null_order":
                if verb == "RESET" or value in ("nulls_last", "nulls_first"):
                    self.null_order = "nulls_last" if verb == "RESET" else value
                    self.settings.discard(name)
                else:
                    self.settings.add(name)
            elif name in SEMANTIC:
                (self.settings.discard if verb == "RESET" else self.settings.add)(name)

    def probe(self, rec: Record) -> Result:
        """Run a query (or a statement that is one) all three ways."""
        res = Result(self.rel, rec.line, _clip(rec.sql, 1000), "", "", "", "", "skipped")
        is_query = rec.kind == "query"
        if is_query:
            exp_vals = _expected_values(rec)
            res.expected = exp_vals if isinstance(exp_vals, str) else _clip(json.dumps(exp_vals))
        else:
            msg = " ".join(rec.expected)
            res.expected = rec.expect + (f": {_clip(msg, 200)}" if msg else "")
        expect_error = rec.expect == "error"

        def outcome(rows: list[list[str]] | None, err: str | None, ordered: bool) -> bool:
            if rec.expect == "maybe":
                return True
            if err is not None:
                return expect_error
            if expect_error:
                return False
            return matches(rec, rows or [], ordered) if is_query else True

        # DuckDB on the test's SQL, the control.
        try:
            table = self.arrow(rec.sql)
            ddb_rows, ddb_err = self.fmt.rows(table), None
            res.duckdb = _show(ddb_rows)
        except Exception as e:  # noqa: BLE001 - DuckDB's error is a result
            ddb_rows, ddb_err = None, _error(e)
            res.duckdb = ddb_err
        self.version += 1  # a query can have side effects (nextval, …)

        if (dml := _modifies(rec.sql)) is not None:
            # DuckDB ran it above, so the state stays the test's.
            res.reason = f"modifies data ({dml} in a query), outside sverify's scope"
            return res
        if ddb_err and _TIME_LIMIT.search(ddb_err):
            # The test checks DuckDB's interrupt (`SET max_execution_time`): a time limit is
            # an outcome no model states, and lifting a query built to run long would run Lean
            # into the checker's watchdog (#2498).
            res.reason = "DuckDB's time limit interrupted it"
            return res
        if self.settings or _REDEFINES.search(rec.sql):
            res.reason = "setting " + ", ".join(sorted(self.settings or {"collation"}))
            return res
        if expect_error and ddb_err and ddb_err.startswith(_FRONTEND):
            # DuckDB's binder or parser, not what the query computes.
            res.reason = "DuckDB frontend error"
            return res
        return self.probe_lift(rec, res, outcome, ddb_rows, ddb_err)

    def probe_lift(
        self,
        rec: Record,
        res: Result,
        outcome: Any,
        ddb_rows: list[list[str]] | None,
        ddb_err: str | None,
    ) -> Result:
        """The rest of `probe`: the query through the SQLGlot lift
        (`sverify.sql_lift`), DuckDB's SQL as it is, with DuckDB's semantics."""
        import ibis
        import sqlglot as sg

        from sverify.sql_lift import expand_table_shorthand, reading
        from sverify_duckdb.sql import DUCKDB_SQL
        from sverify_duckdb.sql import lift_duckdb as lift

        if self.null_order != "nulls_last":
            res.reason = "setting default_null_order"
            return res
        try:
            with reading(DUCKDB_SQL):
                shown = expand_table_shorthand(rec.sql)
            tree = sg.parse_one(shown, read="duckdb")
        except sg.errors.ParseError as e:
            res.cls, res.reason = "refused", f"lift: cannot parse ({_clip(str(e), 100)})"
            return res
        tables = sorted({t.name for t in tree.find_all(sg.exp.Table) if t.name})
        ordered = (
            isinstance(tree, sg.exp.Select | sg.exp.SetOperation)
            and tree.args.get("order") is not None
        )
        if not outcome(ddb_rows, ddb_err, ordered):
            res.reason = "DuckDB's own result differs from the expected one"
            return res
        try:
            rows = self.sync(tables)
        except OverflowError:
            # Too much data to inline (#357): the query on the tables'
            # first rows, against DuckDB's result on those.
            rows, outcome = self.condense(rec, tables)
            res.reason = f"condensed to {MAX_ROWS} rows"
        except Exception as e:  # noqa: BLE001 - a type Arrow or sverify cannot hold
            res.cls, res.reason = "refused", f"tables: {_clip(str(e), 200)}"
            return res
        lower = {n.lower(): n for n in self.con._arrow}
        schemas = {
            t: ibis.Schema.from_pyarrow(self.con._arrow[lower[t.lower()]].schema)
            for t in tables
            if t.lower() in lower
        }
        try:
            lifted = lift(rec.sql, schemas, semantics())
        except Exception as e:  # noqa: BLE001 - the lift refusing (or failing: recorded)
            kind = "" if type(e).__name__ == "UnsupportedError" else f"{type(e).__name__}: "
            res.cls, res.reason = "refused", f"lift: {kind}{_clip(str(e), 200)}"
            return res
        plan = json.dumps(lifted.plan)
        schema = lifted.schema.to_pyarrow()
        return self.judge(
            rec,
            res,
            plan,
            schema,
            rows,
            ordered,
            outcome,
            functools.partial(_lift_issues, rec.sql, schemas),
            functools.partial(_lift_listed, rec.sql, schemas),
        )

    def judge(
        self,
        rec: Record,
        res: Result,
        plan: str,
        schema: pa.Schema,
        rows: dict[str, list[tuple]],
        ordered: bool,
        outcome: Any,
        issues: Any,
        listed: Any = None,
    ) -> Result:
        """Check `plan` and compare Lean's and the engine's results with the
        expected ones."""
        from sverify._lean_eval import lean_values
        from sverify.engine import run_checker, run_plan, written_plan
        from sverify.testing import LeanRaised
        from sverify_dev.checked import ambiguous, checked

        code, out, err = run_checker((), plan)
        if code != 0 or "well-formed: yes" not in out:
            res.cls, res.reason = "refused", f"checker: {_clip((err or out).strip()[-200:], 200)}"
            return res

        # Lean on the plan with the tables inlined.
        lean_err = None
        raised = False  # the evaluator's own error, not a failure of this tool
        lean_rows: list[list[str]] = []
        try:
            inlined = _typed_inline(json.loads(plan), rows, self.con)
        except TypeError as e:
            # A struct, decimal, blob, …: `sverify._lean_eval.literal` has none.
            res.cls, res.reason = (
                "refused",
                f"tables: no Lean literal for a value ({_clip(str(e), 60)})",
            )
            return res
        try:
            values = lean_values(json.dumps(inlined))
            lean_rows = self.fmt.rows(_as_table(values, schema))
            res.lean = _show(lean_rows)
        except subprocess.CalledProcessError as e:
            text = ((e.stderr or "") + (e.output or "")).strip()
            if _NOT_EVALUATED.search(text):
                # A black box or non-ASCII text (`Main.check`): Lean knows no
                # rows to compare. Matched before the message is clipped.
                res.cls, res.reason = "refused", "checker: rows not evaluated (a black box)"
                return res
            lean_err = "error: " + _clip(text[-200:], 200)
        except LeanRaised as e:  # the reference raises (`lean_values`)
            lean_err, raised = _error(e), True
        except Exception as e:  # noqa: BLE001 - recorded
            lean_err = _error(e)
        if lean_err is not None:
            res.lean = lean_err
        if lean_err is not None and semantics() == "portable":
            if not raised:
                # A crash or a timeout of this tool is no evidence either way.
                res.cls, res.reason = "refused", f"tool: {_clip(lean_err, 200)}"
                return res
            # The reference raises: it gives no value, so the plan's text and
            # DuckDB's native result are not in conflict (principle L of #1484).
            res.cls, res.reason = "agree", "reference raises: " + _clip(lean_err, 120)
            return res
        if raised and lean_err is not None and "divByZero" in lean_err:
            # DuckDB's semantics too requires a nonzero divisor of a double (D76,
            # D54 as amended): DuckDB's `±inf` there is no value the lift promises.
            res.cls, res.reason = (
                "agree",
                "precondition, a nonzero divisor (D76): " + _clip(lean_err, 120),
            )
            return res
        lean_ok = outcome(lean_rows, lean_err, ordered)
        flagged = False  # Lean differs, and `verify` flags the query
        try:
            found = [] if lean_ok else issues()
        except Exception as e:  # noqa: BLE001 - `verify` refusing the query
            # sverify does not verify the query, so it never runs it.
            res.cls, res.reason = "refused", f"verify: {type(e).__name__}: {_clip(str(e), 200)}"
            return res
        if found:
            # Not an agreement (`Rel.eval` gives rows), but the verifier warns.
            # A row that raises is NULL in `Rel.eval`, and the error is
            # `verify`'s: `sin('inf'::DOUBLE)` raises in the reference where
            # DuckDB gives NaN (`duckdb-R15-math-domain`, #617). Where the test
            # expects an error, the warning is the reference raising with it.
            res.reason = "verify: " + _clip("; ".join(found), 200)
            flagged = not lean_ok
            lean_ok = outcome(None, res.reason, ordered)

        if semantics() == "portable":
            # L2 compares the reference's value with DuckDB's own on the same
            # text; the plan written back for DuckDB has the reference's
            # meaning, which is not what it is compared with.
            # A `verify` issue is a static "may raise" check, which need not
            # concern the rows that differ. Such a query agrees, with the
            # issue as its reason ("static verify: ..."), and is counted apart
            # in the ledger (`agree_static`), to be read one by one.
            if lean_ok or found:
                res.cls = "agree"
                if found and not lean_ok:
                    res.reason = "static " + (res.reason or "")
            else:
                res.cls, res.side = "disagree", "lean"
            return res

        # DuckDB on the plan Lean writes.
        from sverify.sql import core as sql_core
        from sverify_polars import engine as polars_engine

        refusals = (polars_engine.Unsupported, sql_core.Unsupported)

        engine_ok: bool | None
        try:
            # The plan has DuckDB's semantics, which allows ±inf: no check of
            # the reference's overflow precondition (#575).
            got = run_plan(self.con, written_plan(plan), "duckdb", finite=False)
            eng_rows = self.fmt.rows(got)
            res.engine = _show(eng_rows)
            engine_ok = outcome(eng_rows, None, ordered)
        except refusals as e:
            res.engine, engine_ok = f"refused: {_clip(str(e), 200)}", None
        except Exception as e:  # noqa: BLE001
            if isinstance(e, ValueError) and (
                "rejects the plan" in str(e) or "refuses the plan" in str(e)
            ):
                # The checker refusing the plan, as it writes it (`--write`) or
                # writes the engine's shims into it (`--write-engine`), is a
                # refusal too.
                res.engine, engine_ok = f"refused: {_clip(str(e), 200)}", None
            else:
                res.engine = _error(e)
                engine_ok = outcome(None, res.engine, ordered)
                if (lean_ok or flagged) and engine_ok is False and listed is not None:
                    # The written plan's own check of a reported assumption
                    # (ruling 230): the report lists it and Lean finds it.
                    data = json.dumps(_typed_inline(json.loads(written_plan(plan)), rows, self.con))
                    issues = listed()
                    if why := checked(str(e), issues, data):
                        res.cls, res.reason = "agree", why
                        return res
                    res.reason = ambiguous(str(e), issues)

        if lean_ok and engine_ok is not False:
            res.cls = "agree"
        else:
            res.cls = "disagree"
            res.side = (
                "both"
                if not lean_ok and engine_ok is False
                else "lean"
                if not lean_ok
                else "engine"
            )
        return res


def _check_midnight(name: str, table: pa.Table) -> None:
    """Refuse a table with a time of `24:00:00`, which DuckDB's `TIME` holds
    and Python's `datetime.time`, through which the rows are inlined for
    Lean, does not: it became `00:00:00` (#619)."""
    import pyarrow.compute as pc

    for col, f in zip(table.columns, table.schema, strict=True):
        if pa.types.is_time64(f.type) and f.type.unit == "us":
            top = pc.call_function("max", [col.cast(pa.int64())]).as_py()
            if top is not None and top >= 86_400_000_000:
                raise ValueError(
                    f"column {f.name} of {name} holds 24:00:00, which the rows inlined "
                    "for Lean (Python times) cannot"
                )


def _lift_issues(sql: str, schemas: dict[str, Any]) -> list[str]:
    """The runtime errors and wrap-arounds `verify` cannot rule out, the
    `SUM`s that may overflow among them (#316). The SQL text goes to `verify` as
    it is: `sverify.sql` refuses a query that reads no table, which hid
    `SELECT 7 // 0`'s division by zero (#333)."""
    from sverify.contracts import verify

    # Without inference: an inferred precondition would absorb the overflow
    # the test expects (#619). A query `verify` refuses raises.
    report = verify(sql, tables=schemas, on_inferred="off")
    return [str(i) for i in report.issues + report.assumed]


def _lift_listed(sql: str, schemas: dict[str, Any]) -> list[str]:
    """The issues the report lists: its errors without inference (as
    `_lift_issues`, where an inferred precondition would absorb a wrap) and
    its assumptions as a user gets them under the replay's semantics (an
    assumed `SUM` is an error without inference)."""
    from sverify.contracts import verify

    assumed = verify(sql, tables=schemas, semantics=semantics()).assumed
    return [*_lift_issues(sql, schemas), *map(str, assumed)]


def _inline_rows(table: pa.Table) -> list[tuple]:
    """The rows of `table` to inline for Lean: a `TIMESTAMP_NS` column as its
    counts of nanoseconds, which Python's `datetime` cannot hold (#4077), and
    which `_lean_eval` writes at precision 9 (ruling 457)."""
    cols = [
        c.cast(pa.int64()) if pa.types.is_timestamp(c.type) and c.type.unit == "ns" else c
        for c in table.columns
    ]
    from sverify.engine import arrow_rows

    return arrow_rows(pa.table(cols, names=table.column_names))


def _typed_inline(plan: dict, rows: dict[str, list[tuple]], con: Any) -> dict:
    """`inline_tables`, with each NULL typed as its column (not `i64`)."""
    from sverify._lean_eval import inline_tables

    plan = inline_tables(plan, rows)

    def walk(node: object) -> None:
        if isinstance(node, dict):
            if "virtualTable" in node and "baseSchema" in node:
                types = node["baseSchema"].get("struct", {}).get("types", [])
                for row in node["virtualTable"].get("expressions", []):
                    for i, f in enumerate(row["fields"]):
                        lit = f.get("literal", {})
                        if "null" in lit and i < len(types):
                            lit["null"] = types[i]
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(plan)
    return plan


def _nested(v: Any, t: pa.DataType) -> Any:
    """Lean's value of a nested type for Arrow: a struct is the list of its
    fields in the model (`docs/nested-values.md`), a dict by name in Arrow."""
    if v is None:
        return None
    if pa.types.is_struct(t) and isinstance(v, list):
        return {t.field(k).name: _nested(x, t.field(k).type) for k, x in enumerate(v)}
    if (pa.types.is_list(t) or pa.types.is_large_list(t)) and isinstance(v, list):
        return [_nested(x, t.value_type) for x in v]
    return v


def _as_table(values: list[tuple], schema: pa.Schema) -> pa.Table:
    """Lean's values as a table of the lifted plan's output schema: timestamps
    and dates come back as integer codes."""
    from sverify._lean_eval import EPOCH

    cols = []
    for i, f in enumerate(schema):
        col = [r[i] for r in values]
        t = f.type
        try:
            if pa.types.is_timestamp(t) and t.unit == "ns":
                # Counts of nanoseconds, as the column's cells were inlined (#4077).
                t = pa.timestamp("ns", t.tz)
            elif pa.types.is_timestamp(t):
                col = [None if v is None else EPOCH + dt.timedelta(microseconds=v) for v in col]
                t = pa.timestamp("us", t.tz)
            elif pa.types.is_date(t):
                col = [None if v is None else EPOCH.date() + dt.timedelta(days=v) for v in col]
                t = pa.date32()
            elif pa.types.is_time(t):
                # Microseconds since midnight.
                col = [
                    None if v is None else (dt.datetime.min + dt.timedelta(microseconds=v)).time()
                    for v in col
                ]
                t = pa.time64("us")
            elif pa.types.is_duration(t):
                col = [None if v is None else dt.timedelta(microseconds=v) for v in col]
                t = pa.duration("us")
            elif pa.types.is_interval(t):
                # The model's intervals are microseconds.
                col = [
                    None
                    if v is None
                    else pa.scalar((0, 0, v * 1000), pa.month_day_nano_interval()).as_py()
                    for v in col
                ]
            elif pa.types.is_string(t) or pa.types.is_large_string(t) or pa.types.is_string_view(t):
                t = pa.string()
            elif pa.types.is_struct(t) or pa.types.is_list(t) or pa.types.is_large_list(t):
                col = [_nested(v, t) for v in col]
            arr = pa.array(col, t)
            if pa.types.is_integer(t) and any(isinstance(v, float) for v in col):
                raise TypeError("a double in an integer column")
            cols.append(arr)
        except (pa.ArrowInvalid, pa.ArrowTypeError, OverflowError, TypeError):
            # A value outside the type (an unbounded integer, …): as text.
            cols.append(pa.array([None if v is None else str(v) for v in col], pa.string()))
    return pa.table(cols, names=[f"c{i}" for i in range(len(cols))])


def replay_file(path: Path, rel: str) -> tuple[list[Result], str | None]:
    """The results of one test file, and why it was skipped (if it was)."""
    tf = parse(path.read_text(encoding="utf-8", errors="replace"))
    if tf.skip:
        return [], tf.skip
    if os.environ.get("SVERIFY_SLT_PROGRESS"):
        # Which file a worker is on: a replay that hangs names it.
        print(f"replaying: {rel}", flush=True)
    # A new process database for each file: a DuckDB `FATAL` error
    # invalidates a database for good, and every file a worker replayed
    # after it would fail, which ones depending on scheduling (#407).
    from sverify_duckdb import database

    database.reset()
    with tempfile.TemporaryDirectory(prefix="sverify-slt-") as tmp:
        return _replay(tf, rel, tmp), None


#: How long one query may keep the checker busy, in seconds. Past it the replay
#: kills the checker (Lean evaluating a plan that does not finish on a test's
#: few rows), records the query as skipped with the reason, and goes on.
CHECK_TIMEOUT = 120
#: A query slower than this (seconds) is logged as slow (not in the ledger,
#: whose contents stay the same from run to run): leads on checker performance.
SLOW = 10


@contextlib.contextmanager
def _watchdog(seconds: float) -> Iterator[list[bool]]:
    """Kill the checker if the block runs longer than `seconds`; yields a flag
    that says whether it did."""
    from sverify import engine

    fired = [False]

    def kill() -> None:
        fired[0] = True
        if (proc := engine._CHECKER.proc) is not None:
            proc.kill()

    timer = threading.Timer(seconds, kill)
    timer.daemon = True
    timer.start()
    try:
        yield fired
    finally:
        timer.cancel()


def _replay(tf: TestFile, rel: str, tmp: str) -> list[Result]:
    rp = Replay(rel)
    results: list[Result] = []
    for rec in tf.records:
        # Files a test writes go to a temporary directory.
        for key in ("__TEST_DIR__", "{TEST_DIR}", "{TEMP_DIR}"):
            rec.sql = rec.sql.replace(key, tmp)
        probe = _PROBE.match(rec.sql) is not None
        if rec.skip or rec.connection:
            if probe:
                why = rec.skip or f"connection {rec.connection}"
                results.append(
                    Result(
                        rel, rec.line, _clip(rec.sql, 1000), "", "", "", "", "skipped", reason=why
                    )
                )
            continue
        if not probe:
            rp.statement(rec)
            continue
        try:
            start = time.monotonic()
            with _watchdog(CHECK_TIMEOUT) as fired:
                res = rp.probe(rec)
            if (took := time.monotonic() - start) > SLOW:
                print(f"slow: {rel}:{rec.line} {took:.0f} s {_clip(rec.sql, 150)!r}", flush=True)
            if fired[0]:
                res.cls, res.side = "skipped", None
                res.reason = f"harness: the checker took over {CHECK_TIMEOUT} s"
            results.append(res)
        except (KeyboardInterrupt, SystemExit):
            raise
        except BaseException as e:  # noqa: BLE001 - the harness goes on (a crash in a native library, …)
            results.append(
                Result(
                    rel,
                    rec.line,
                    _clip(rec.sql, 1000),
                    "",
                    "",
                    "",
                    "",
                    "skipped",
                    reason=f"harness: {_error(e)}",
                )
            )
    return results


def _replay_one(args: tuple[str, str]) -> tuple[str, list[dict], str | None]:
    path, rel = args
    try:
        results, skip = replay_file(Path(path), rel)
    except (KeyboardInterrupt, SystemExit):
        raise
    except BaseException as e:  # noqa: BLE001
        return rel, [], f"harness: {_error(e)}"
    return rel, [asdict(r) for r in results], skip


# --- ledger --------------------------------------------------------------------------

CLASSES = replay_ledger.outcomes()


@dataclass(frozen=True)
class Known:
    """What explains the `disagree` entries of some test files: an open issue
    (`#909`), a fact (`duckdb-R6`, in `engines/duckdb/facts/`) or an
    upstream bug (`DD-6`, in `docs/upstream/bugs/`)."""

    by: str
    files: tuple[str, ...]
    sql: str = ""
    """A regular expression the entry's SQL matches (searched, any case)."""

    def matches(self, r: Mapping[str, Any]) -> bool:
        return r["file"] in self.files and re.search(self.sql, r["sql"], re.I) is not None


#: The recorded disagreements by what explains them (#747).
#: `engines/duckdb/tests/test_unexplained.py` fails on a `disagree` entry of a
#: ledger that none matches, and on an entry here that no ledger needs.
KNOWN: tuple[Known, ...] = (
    # Two SUMs in one query: the written plan's tagged check raises (the sum leaves 64 bits, as
    # DuckDB's HUGEINT sum does), and the harness cannot tell which of the two listed issues
    # raised (`checked.AMBIGUOUS`, ruling 236, C1). One SUM of the same shape agrees (#2162).
    Known("#2162", ("aggregate/sparse_clustered_aggregation.test",), r"sum\(.*sum\("),
    # `AND` runs in order in DuckDB's filter, and `CASE` and `COALESCE` run an operand only on
    # the rows that reach it; in the reference both `AND` operands run, and the written plan's
    # raising operand raises.
    Known(
        "duckdb-exec-short-circuit",
        (
            "cast/signed_cast_repro.test",
            "error/test_try_in_clause.test",
            "function/generic/case_short_circuit.test",
            "function/generic/constant_argument_errors.test",
            "projection/coalesce_error.test",
        ),
    ),
    # `MIN % -1` raised at 2.0.0 and is 0 at 2.0.1 (D70, error-side).
    Known(
        "duckdb-int-modulus-min-neg-one",
        (
            "function/numeric/test_mod_min_negative_one.test",
            "function/numeric/test_modulo_min_by_minus_one.test",
        ),
    ),
    # UNPIVOT names a row by the IN list's spelling, DuckDB by the column's declaration (#4076).
    Known("#4076", ("pivot/test_unpivot.test",), r"UNPIVOT"),
    # A double that overflows is ±inf in DuckDB; the reference raises.
    Known(
        "duckdb-double-overflow",
        ("aggregate/aggregates/test_stddev.test", "overflow/test_numeric_overflow.test"),
    ),
    # `ascii` of a non-ASCII character, and `upper`/`lower` of characters the engines map
    # differently: DuckDB gives a value, the reference raises (D43, D51), as does the written
    # plan's guard.
    Known("duckdb-ascii", ("function/string/test_ascii.test",), r"\bascii\("),
    Known("duckdb-case-mapping", ("function/string/test_caseconvert.test",), r"\b(upper|lower)\("),
    # The written plan does not raise on a length past 32 bits.
    Known("duckdb-substring-range", ("function/string/test_substring.test",), r"4294967296"),
    # Trigonometry of ±inf: NaN in DuckDB, a domain error in the reference.
    Known("duckdb-R15-math-domain", ("types/float/nan_functions.test",), r"\b(a?sin|a?cos|tan)\("),
    # A NULL element in a list comparison: DuckDB orders it last, the reference
    # gives NULL (D54's listed exception `list_null_order`, #2163: the lift lists it under every
    # semantics, so under `--semantics reference` the record counts as explained).
    Known("duckdb-R11", ("types/nested/list/list_comparison_stale_positions.test",), r" [<>]=? "),
    # `list_contains` of an empty list and a NULL needle: FALSE in DuckDB 2.0.1, NULL in the
    # model and the written plan (D54's listed exception).
    Known(
        "duckdb-list-contains-null",
        ("function/list/list_position_null_needle.test",),
        r"list_contains",
    ),
    # A cast below a join: DuckDB 2.0.1 still raises natively, the written plan no longer does
    # (error-side; `verify` flags the cast at both versions).
    Known(
        "duckdb-exec-filter-pushdown",
        ("function/generic/test_barrier.test", "optimizer/secure_view_pushdown.test"),
        r"sec\.s::INT = 42",
    ),
)


def explained_by(r: Mapping[str, Any]) -> str | None:
    """The issue, fact or upstream bug that explains a `disagree` entry."""
    return next((k.by for k in KNOWN if k.matches(r)), None)


#: The fields a ledger keeps of a refused or skipped query: what and why.
_BRIEF = ("file", "line", "sql", "cls", "reason")


def _compact(r: dict) -> dict:
    """A result as the ledger keeps it: all three results of a query that
    ran, the reason alone of one that did not; long values clipped."""
    keep = r if r["cls"] in ("agree", "disagree") else {k: r.get(k) for k in _BRIEF}
    n = 300 if r["cls"] == "disagree" else 120
    return {
        k: _clip(v, n) if isinstance(v, str) and k != "file" else v
        for k, v in keep.items()
        if v not in (None, "")
    }


def write_ledger(
    area: str,
    version: str,
    results: list[dict],
    skipped_files: dict[str, str],
    out: Path = REPLAY_DIR,
    head: dict | None = None,
) -> Path:
    """`<out>/<area>.json`: one result per line, sorted by file and line.
    `head` adds to (or replaces) the keys before the results. A ledger's `"duckdb"` is the
    version of its area's run; `"refreshed"` (file to version) marks the entries of single files
    replayed at another version after it, and a whole-area run writes none (#2045)."""
    out.mkdir(parents=True, exist_ok=True)
    results = sorted(results, key=lambda r: (r["file"], r["line"]))
    sides = Counter(r["side"] for r in results if r["cls"] == "disagree")
    # Agreements where the written plan was refused: Lean's rows matched
    # DuckDB's (the eval check), but no engine ran the plan back (the round-trip check).
    eval_only = _eval_only(results)
    static = sum(
        1 for r in results if r["cls"] == "agree" and str(r.get("reason") or "").startswith(STATIC)
    )
    checked_n = sum(
        1 for r in results if r["cls"] == "agree" and str(r.get("reason") or "").startswith(CHECKED)
    )
    head = {
        **{
            "duckdb": version,
            "source": source(version),
            "license": "test/sql © Stichting DuckDB Foundation, MIT (LICENSE-duckdb)",
            "area": area,
            "summary": replay_ledger.counts(results, CLASSES, "cls"),
            "agree_eval_only": eval_only,
            "agree_static": static or None,
            "agree_checked": checked_n or None,
            "disagree_sides": dict(sorted(sides.items())),
            "skipped_files": dict(sorted(skipped_files.items())),
        },
        **(head or {}),
    }
    path = out / f"{area.replace('/', '__')}.json"
    lines = ["{"]
    for k, v in head.items():
        if v is None:
            continue
        lines.append(f"  {json.dumps(k)}: {json.dumps(v, sort_keys=True)},")
    lines.append('  "results": [')
    body = ["    " + json.dumps(_compact(r), ensure_ascii=False) for r in results]
    lines.append(",\n".join(body))
    lines.append("  ]")
    lines.append("}")
    path.write_text("\n".join(lines) + "\n")
    return path


def _eval_only(results: list[dict]) -> int:
    """The agreements no engine ran back: the writer refused the plan."""
    return sum(
        1
        for r in results
        if r["cls"] == "agree" and str(r.get("engine") or "").startswith("refused")
    )


def write_summary(out: Path = REPLAY_DIR, readme: Path | None = None) -> Path:
    """The totals and table between `readme`'s `slt` markers (`summary_lines`).
    `readme` defaults to `FACTS_README` for the committed ledgers and to
    `<out>/README.md` for any other directory."""
    if readme is None:
        readme = FACTS_README if out == REPLAY_DIR else out / "README.md"
    return generated.write_block(readme, "slt", summary_lines(out, readme), create=True)


def summary_lines(out: Path, readme: Path) -> list[str]:
    """The totals and a row per ledger in `out` (DuckDB's tests and the
    fuzzer's, counted apart), linked from `readme`."""
    rows = []
    totals: Counter[str] = Counter()  # DuckDB's tests
    fuzz: Counter[str] = Counter()  # `sverify_dev.duckdb_fuzz`'s queries
    for p in sorted(out.glob("*.json")):
        led = json.loads(p.read_text())
        if "summary" not in led:
            continue  # not a ledger (`probes.json`)
        s = led["summary"]
        if led["area"].startswith("fuzz/"):
            fuzz.update(s)
        else:
            totals.update(s)
            totals["files"] += len(led["skipped_files"])
        reasons = Counter(
            (r.get("reason") or "").split(":")[0] for r in led["results"] if r["cls"] == "refused"
        )
        top = ", ".join(f"{k} {n}" for k, n in reasons.most_common(2))
        d = led.get("disagree_sides", {})
        sides = ", ".join(f"{k} {n}" for k, n in sorted(d.items()))
        link = Path(os.path.relpath(p, readme.parent)).as_posix()
        rows.append(
            f"| [{led['area']}]({link}) | {s['agree']} | {_eval_only(led['results'])} "
            f"| {s['disagree']} | {sides} "
            f"| {s['refused']} | {s['skipped']} | {len(led['skipped_files'])} | {top} |"
        )
    queries = sum(totals[k] for k in CLASSES)
    return [
        f"Totals over {queries} queries of DuckDB's tests: {totals['agree']} agree, "
        f"{totals['disagree']} disagree, {totals['refused']} refused, "
        f"{totals['skipped']} skipped ({totals['files']} files skipped whole). "
        f"The fuzzer's ledgers (`fuzz/*`) hold {sum(fuzz[k] for k in CLASSES)} "
        f"generated queries: {fuzz['agree']} agree, {fuzz['disagree']} disagree.",
        "",
        "| Area | Agree | Eval only | Disagree | Disagree side | Refused | Skipped "
        "| Files skipped | Refused by |",
        "|---|---:|---:|---:|---|---:|---:|---:|---|",
        *rows,
    ]


def test_files(root: Path, areas: Sequence[str]) -> dict[str, list[tuple[str, str]]]:
    """`.test` files under `root/test/sql` by area, for the areas named (all
    if none): an area matches itself and its subareas."""
    base = root / "test" / "sql"
    found: dict[str, list[tuple[str, str]]] = {}
    for p in sorted(base.rglob("*.test")):
        rel = p.relative_to(base).as_posix()
        area = area_of(rel)
        if areas and not any(
            area == a or area.startswith(a + "/") or rel.startswith(a) for a in areas
        ):
            continue
        found.setdefault(area, []).append((str(p), rel))
    return found


#: How long one test file may take, in seconds. Past it the replay stops the
#: file's worker and records the file as skipped (`timeout: …`): a hang, or a
#: test slow by design, then shows by name instead of stalling the run.
FILE_TIMEOUT = 300


def _worker(conn: Connection) -> None:
    """Replay the files `conn` sends until it sends None. The worker leads a
    process group of its own, so that stopping it stops its checker too."""
    os.setsid()
    while (task := conn.recv()) is not None:
        conn.send(_replay_one(task))


def _start_worker(ctx: Any) -> tuple[Connection, Any]:
    here, there = ctx.Pipe()
    proc = ctx.Process(target=_worker, args=(there,), daemon=True)
    proc.start()
    there.close()
    return here, proc


def _stop_worker(conn: Connection, proc: Any) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    proc.join()
    conn.close()


def record_time(rel: str, seconds: float) -> None:
    """Append a file's replay time to `$SVERIFY_SLT_TIMINGS`, if set: what
    `sverify_dev.shard_durations` balances `duckdb-replay`'s shards by."""
    if path := os.environ.get("SVERIFY_SLT_TIMINGS"):
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"file": rel, "s": round(seconds, 3)}) + "\n")


def replay_files(
    files: list[tuple[str, str]], jobs: int, timeout: float = FILE_TIMEOUT
) -> Iterator[tuple[str, list[dict], str | None]]:
    """`_replay_one` on each file, in `jobs` worker processes, one file at a
    time each. A file whose worker dies (a crash in a native library) or that
    takes over `timeout` seconds is skipped, with the reason, and its worker
    replaced; the others go on."""
    ctx = multiprocessing.get_context("spawn")
    todo = list(reversed(files))
    idle = [_start_worker(ctx) for _ in range(min(jobs, len(files)))]
    busy: dict[Connection, tuple[Any, tuple[str, str], float]] = {}
    try:
        while todo or busy:
            while idle and todo:
                conn, proc = idle.pop()
                task = todo.pop()
                conn.send(task)
                busy[conn] = (proc, task, time.monotonic())
            due = min(start + timeout for _, _, start in busy.values())
            ready = mp_connection.wait(list(busy), max(0.0, due - time.monotonic()))
            for conn in cast(list[Connection], ready):
                proc, task, start = busy.pop(conn)
                try:
                    out = conn.recv()
                except EOFError:
                    _stop_worker(conn, proc)
                    idle.append(_start_worker(ctx))
                    yield task[1], [], "harness: the replay process crashed"
                    continue
                record_time(task[1], time.monotonic() - start)
                idle.append((conn, proc))
                yield out
            now = time.monotonic()
            for conn, (proc, task, start) in list(busy.items()):
                if now - start >= timeout:
                    del busy[conn]
                    _stop_worker(conn, proc)
                    idle.append(_start_worker(ctx))
                    yield task[1], [], f"timeout: the file took over {timeout:.0f} s"
    finally:
        for conn, _ in idle:
            with contextlib.suppress(OSError):
                conn.send(None)
        for conn, (proc, _, _) in busy.items():
            _stop_worker(conn, proc)
        for conn, proc in idle:
            proc.join(timeout=5)
            if proc.is_alive():
                _stop_worker(conn, proc)


def refresh_ledger(
    old: dict | None,
    files: Sequence[str],
    version: str,
    results: list[dict],
    skipped: dict[str, str],
) -> tuple[list[dict], dict[str, str], dict | None]:
    """The ledger of an area after `files` (relative to `test/sql`) were replayed
    alone at `version`: their entries replace the ones of the same files, every
    other entry stays, and the head says which files are newer than the area's run
    (`"refreshed"`). Without an `old` ledger the area is new: its run is at
    `version`, whole, and nothing is refreshed. Returns the entries, the skipped
    files and the head's overrides for `write_ledger`."""
    if old is None:
        return results, skipped, None
    named = set(files)
    kept = [r for r in old["results"] if r["file"] not in named]
    gone = {k: v for k, v in old.get("skipped_files", {}).items() if k not in named}
    head = {
        "duckdb": old["duckdb"],
        "source": old["source"],
        "refreshed": {**old.get("refreshed", {}), **{f: version for f in sorted(named)}},
    }
    return kept + results, gone | skipped, head


def refresh_files(
    root: Path, version: str, files: Sequence[str], out: Path, jobs: int
) -> list[Path]:
    """Replay the named `.test` files (relative to `test/sql`) at `version`, and
    merge each area's entries into its committed ledger with `write_ledger`
    (`refresh_ledger`), so a changed file of an area too large to replay whole
    is replayed alone (#2045, ruling 225 A5)."""
    base = root / "test" / "sql"
    by_area: dict[str, list[str]] = {}
    for rel in files:
        if not (base / rel).is_file():
            raise SystemExit(f"{rel}: no such test file at {version}")
        by_area.setdefault(area_of(rel), []).append(rel)
    written = []
    for area, rels in sorted(by_area.items()):
        path = out / f"{area.replace('/', '__')}.json"
        old = json.loads(path.read_text()) if path.exists() else None
        results: list[dict] = []
        skipped: dict[str, str] = {}
        for rel, res, skip in replay_files([(str(base / r), r) for r in rels], jobs):
            results += res
            if skip:
                skipped[rel] = skip
        results, skipped, head = refresh_ledger(old, rels, version, results, skipped)
        written.append(
            write_ledger(area, old["duckdb"] if old else version, results, skipped, out, head=head)
        )
        print(f"{area}: {len(rels)} file(s) replayed at {version} -> {written[-1]}", flush=True)
    return written


def main(argv: Sequence[str] | None = None) -> None:
    replay_ledger.pin_utc()
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("areas", nargs="*", help="areas under test/sql (default: all)")
    parser.add_argument("--version", help="DuckDB version (default: uv.lock's)")
    parser.add_argument(
        "--files",
        nargs="+",
        metavar="TEST",
        help="replay only these .test files (relative to test/sql) and merge their entries into "
        'their areas\' ledgers, which keep the version of their own run ("refreshed")',
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="the ledgers' directory (default: engines/duckdb/replay, or its portable/ "
        "subdirectory under --semantics portable)",
    )
    parser.add_argument("--jobs", type=int, default=2, help="processes (default 2)")
    parser.add_argument("--resume", action="store_true", help="skip areas with a ledger")
    parser.add_argument(
        "--write-summary",
        action="store_true",
        help="only rewrite the summary table from the ledgers in --out, replaying nothing",
    )
    parser.add_argument(
        "--semantics",
        choices=("duckdb", "portable"),
        default="duckdb",
        help="the semantics the lift reads the queries under; with portable, an agreement is "
        "DuckDB's own value or the reference raising (#1484, L2)",
    )
    args = parser.parse_args(argv)
    os.environ[SEMANTICS_ENV] = args.semantics
    if args.out is None:
        args.out = REPLAY_DIR / "portable" if args.semantics == "portable" else REPLAY_DIR
    if args.write_summary:
        write_summary(args.out)
        return
    version = args.version or duckdb_version()
    root = fetch(version)
    if args.files:
        refresh_files(root, version, args.files, args.out, args.jobs)
        write_summary(args.out)
        return
    for area, files in test_files(root, args.areas).items():
        path = args.out / f"{area.replace('/', '__')}.json"
        if args.resume and path.exists():
            continue
        results: list[dict] = []
        skipped: dict[str, str] = {}
        for rel, res, skip in replay_files(files, args.jobs):
            results += res
            if skip:
                skipped[rel] = skip
        # Only a reference ledger says so: the committed ones stay as they are.
        head = {"semantics": "portable"} if args.semantics == "portable" else None
        path = write_ledger(area, version, results, skipped, args.out, head=head)
        counts = Counter(r["cls"] for r in results)
        print(f"{area}: {dict(counts)} ({len(skipped)} files skipped) -> {path}", flush=True)
    write_summary(args.out)


if __name__ == "__main__":
    main()
