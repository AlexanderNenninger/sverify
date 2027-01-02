"""Replay Spark's own SQL tests through sverify's lift of Spark SQL (#2615 S1).

Maintainer tooling (`sverify_dev`): not in the wheel, and not part of sverify's
API.

Spark's golden files (`sql-tests/results/*.sql.out` at v4.3.0, Apache-2.0,
fetched by `sverify_dev.spark_tests`) hold each query of Spark's SQL tests
with the output Spark's developers recorded. This module reads each file's
cases in order, with no JVM: setup statements build the file's tables, and
each query is lifted by Spark's front end (`sverify_spark.sql`, #866) under
`semantics="spark"` and evaluated by the model (`Rel.eval`, `substrait-check`)
on those tables. Its rows are compared with the golden output, parsed into
typed values (ruling 288 G1–G4). A query is

* `agree`: the model gives the golden rows (as a bag, in order under ORDER
  BY), or raises where Spark raises an error the map `RAISES` names;
* `disagree`: it gives other rows, raises where Spark gives rows, or the
  lift reads a query Spark rejects when it parses or analyses it;
* `refused`: the lift refuses it (`construct` names the refusal), or the
  checker refuses its plan (`checker`);
* `skipped`: the replay cannot judge it: its file or `--SET` puts a setting
  off the Spark profile (`nonansi/`, H1, Q4), its setup is not read (H2), it
  is nondeterministic, a window reads the order of rows its data ties (ruling
  481 C1), Spark's error at run time has no entry in `RAISES` (G4), its text
  cannot be parsed back (G1, G3), or the control did not reproduce the golden
  output with sverify's Spark session (H1: `control.json`).

The setup reader is conservative (H2). A view or table of literal `VALUES`
takes its column types from Spark's literal types (spark-literal-types); a
view of a query is the model's rows for that query, where the lift reads it;
`CREATE TABLE` with an `INSERT … VALUES` keeps a row only when each literal
has its column's type or widens to it. Anything else leaves the table
unknown, and the queries that read it are skipped.

The control (`control`, a homelab run with a JVM) runs every case on a
session with sverify's `SPARK_CONF` and records which outputs it reproduces
(`engines/spark/replay/control.json`): Spark generates the golden files under
its own settings (another time zone, case-insensitive names), and only a
reproduced query enters the gate.

`python -m sverify_dev.spark_replay` writes a ledger per golden file into
`engines/spark/replay/` with `--write` (query hashes, no query text) and the
summary in `engines/spark/facts/README.md`; `--check` fails on a lost
agreement and on a new disagreement, as `duckdb-replay` does (H3).
"""

from __future__ import annotations

import argparse
import collections
import contextlib
import hashlib
import json
import math
import os
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from sverify_dev import generated, replay_ledger, spark_tests

ROOT = Path(__file__).resolve().parents[3]
LEDGERS = ROOT / "engines" / "spark" / "replay"
CONTROL = LEDGERS / "control.json"
#: For each agreement on rows, what Spark gives when it runs the lowered plan
#: (`--engine`, a JVM run): `agree`, or why not.
ENGINE = LEDGERS / "engine.json"


def stored_ledgers() -> dict[str, dict[str, Any]]:
    """The committed ledgers by area: every JSON file beside `control.json`
    and `engine.json` but those two."""
    return replay_ledger.stored(LEDGERS, but=[CONTROL, ENGINE])


README = ROOT / "engines" / "spark" / "facts" / "README.md"
OUTCOMES = replay_ledger.outcomes()

#: The golden files' directories outside the Spark profile, skipped whole.
SKIP_DIRS = {
    "nonansi": "ANSI off, outside the Spark profile",
    "udf": "Python and Scala UDFs",
    "udaf": "user-defined aggregates",
    "udtf": "user-defined table functions",
    "scripting": "SQL scripting",
    "variant": "the VARIANT type",
}

#: What a refusal waits on where it has no issue (its `issue` field) and its
#: message names no upstream bug (SG-12): a design reason, by a phrase of the
#: message. A refusal that matches none fails `test_every_refusal_waits_on_something`.
DESIGNS: tuple[tuple[str, str], ...] = (
    ("write this step in Ibis", "outside the SQL lift's subset on every dialect; Ibis states it"),
    ("cannot resolve the SQL's names", "a name the declared schemas lack"),
    ("which is not an input", "a name the declared schemas lack"),
    ("only the inputs' tables can be read", "a name the declared schemas lack"),
    ("alias one of them", "an ambiguous output name the user renames"),
    ("rename the alias", "an ambiguous output name the user renames"),
    ("HAVING without GROUP BY", "a HAVING the user gives a GROUP BY"),
    ("is a HUGEINT", "a literal past the model's integers; the message says how to write it"),
    ("is not supported; cast the column", "a type the model lacks"),
    ("SQLGlot cannot parse", "SQL that SQLGlot's Spark dialect does not parse"),
    ("is not allowed here", "an aggregate where SQL allows none"),
    ("Spark resolves names by their case", "a name the user writes in its declared case"),
    ("does not fit; write a value", "a constant its type does not hold"),
    ("is named all", "GROUP BY ALL beside a column named all, which Spark groups by"),
    ("with neither a column nor an aggregate", "GROUP BY ALL without a key; the hint drops it"),
    ("doesn't count every row", "a count of a `*` by its columns; the hint names them"),
    ("after a query in parentheses", "a clause the user writes inside the parentheses"),
    ("starts with a query and has no alias", "a join in parentheses the user gives an alias"),
    ("integer overflows", "a constant cast that overflows; the checker refuses it before it runs"),
    ("Lean's model does not cover it", "a plan the checker refuses; the coverage issues track it"),
    ("which the engines reject", "SQL the engines reject; the lift refuses it, saying why"),
    ("which Spark rejects", "SQL Spark rejects; the lift refuses it, saying why"),
    ("takes one argument", "a call of several arguments the hint rewrites as one"),
    ("sorts by nothing", "a constant sort key, which orders nothing; the hint drops it"),
    ("EXISTS of a subquery is read", "EXISTS as a value, NULL in Spark beside an empty aggregate"),
    ("by the setting spark.sql.timestampType", "TIMESTAMP as a cast's type, which a setting names"),
    ("is an instant of the session's time zone", "a TIMESTAMP whose text gives no offset"),
    ("Spark reads doubled parentheses", "IN ((SELECT …)), which the hint writes with one pair"),
    ("GROUP BY ALL with a subquery", "GROUP BY ALL beside a subquery; the hint names the keys"),
)

#: The issue a refusal waits on where the shared lift's message gives it no
#: `issue`, by a phrase of the message.
TRACKED: tuple[tuple[str, int], ...] = (("correlated s", 813),)
_UPSTREAM = re.compile(r"\b(?:SG|DD|PL|SP|IB)-\d+\b")


def waits_on(message: str, issue: int | None = None) -> dict[str, Any]:
    """What a refusal waits on: its `issue` (or `TRACKED`'s), the upstream bug its
    `message` names, or its design reason (`DESIGNS`); empty if none."""
    issue = issue or next((n for phrase, n in TRACKED if phrase in message), None)
    if issue is not None:
        return {"issue": issue}
    if m := _UPSTREAM.search(message):
        return {"upstream": m[0]}
    return next(({"design": why} for phrase, why in DESIGNS if phrase in message), {})


#: Spark's error classes the model's raises stand for (G4): each with the
#: fact that states Spark raises it and the reference's issue kinds
#: (`Substrait.Issue`, `core/Sverify/Core/Issue.lean`) it pairs with. A raise
#: of another kind than its class's is a disagreement; any other error class
#: is skipped.
RAISES: dict[str, tuple[str, frozenset[str]]] = {
    "ARITHMETIC_OVERFLOW": ("spark-int-arith", frozenset({"wraps", "overflow", "sumWraps"})),
    "DIVIDE_BY_ZERO": ("spark-int-modulus", frozenset({"divByZero"})),
    "CAST_OVERFLOW": ("spark-cast-int-narrow", frozenset({"badCast"})),
    "NUMERIC_VALUE_OUT_OF_RANGE.WITH_SUGGESTION": ("spark-decimal-arith", frozenset({"overflow"})),
    "REMAINDER_BY_ZERO": ("spark-decimal-modulus", frozenset({"divByZero"})),
}


#: The exceptions Spark raises when it parses or analyses a query, before it
#: reads any row: the lift reading such a query is a disagreement (#4667).
_ANALYSIS = re.compile(r"org\.apache\.spark\.sql\.(\w+\.)*(\w*AnalysisException|ParseException)\b")


def _issue(raised: object) -> str:
    """The issue kind of the checker's raise (`Substrait.Issue.wraps`)."""
    return str(raised).strip().rsplit(".", 1)[-1]


#: Functions whose value changes from run to run: their queries are skipped.
_NONDETERMINISTIC = re.compile(
    r"\b(rand|randn|random|uuid|now|current_(date|timestamp|time|timezone|user|database)|"
    r"shuffle|monotonically_increasing_id|spark_partition_id|input_file_name)\b",
    re.I,
)


# -- the session: tables built by setup statements ---------------------------------


@dataclass
class Table:
    """A table the setup statements built: its Ibis schema and its rows.
    A view's `reads` are the tables it reads, lowercased: Spark binds a view
    when it is read, so a change to one of them leaves the view unknown."""

    schema: Any
    rows: list[tuple]
    reads: frozenset[str] = frozenset()


@dataclass
class Session:
    """The tables a golden file's setup statements built so far, by name;
    a name mapped to None was created in a way the replay does not read."""

    tables: dict[str, Table | None] = field(default_factory=dict)
    #: After `USE`, names resolve in another database: nothing is read since.
    lost: bool = False

    def key(self, name: str) -> str:
        """The name a table was created under: Spark resolves table names
        without their case in the suite's sessions, and the lift reads the
        name as created (the query's own case is the lift's to check, C2)."""
        return next((k for k in self.tables if k.lower() == name.lower()), name)

    def changed(self, name: str) -> None:
        """`name` was created, dropped or written: the views reading it,
        and the views reading those, are unknown from now on."""
        todo = [name.lower()]
        while todo:
            n = todo.pop()
            for k, t in self.tables.items():
                if t is not None and n in t.reads:
                    self.tables[k] = None
                    todo.append(k.lower())

    def forget(self) -> None:
        """A statement the reader cannot follow ran: every table is unknown."""
        for k in self.tables:
            self.tables[k] = None


def _literal(node: Any) -> tuple[str, Any]:
    """A literal of a `VALUES` row as Spark types it: (`"int"`, `"bigint"`,
    `"string"`, `"boolean"`, `"null"`, `"decimal(p,s)"` or `"double"`, value).

    Raises:
        ValueError: The cell is no literal the reader knows.
    """
    import sqlglot.expressions as sge

    neg = False
    if isinstance(node, sge.Neg):
        neg, node = True, node.this
    if isinstance(node, sge.Null):
        return "null", None
    if isinstance(node, sge.Boolean) and not neg:
        return "boolean", bool(node.this)
    if isinstance(node, sge.Literal):
        text = node.this
        if node.is_string and not neg:
            return "string", text
        if re.fullmatch(r"\d+", text):
            v = -int(text) if neg else int(text)
            if -(2**31) <= v < 2**31:
                return "int", v
            if -(2**63) <= v < 2**63:
                return "bigint", v
        if m := re.fullmatch(r"(\d*)\.(\d*)", text):
            v = Decimal(("-" if neg else "") + text)
            return f"decimal({max(len(m[1]) + len(m[2]), 1)},{len(m[2])})", v
        if re.fullmatch(r"[\d.]+[eE][+-]?\d+", text):
            return "double", float(("-" if neg else "") + text)
    raise ValueError(f"not a literal the setup reader knows: {node.sql('spark')[:40]}")


_IBIS = {"int": "int32", "bigint": "int64", "string": "string", "boolean": "boolean"}


def _column_type(kinds: Iterable[str]) -> str | None:
    """The Ibis type of a `VALUES` column from its cells' Spark types: one
    type, `INT` widened to `BIGINT`, NULLs taking the others' type; None
    where Spark would coerce otherwise (the reader does not follow it)."""
    found = {k for k in kinds if k != "null"}
    if found <= {"int", "bigint"} and found:
        return "int64" if "bigint" in found else "int32"
    if len(found) == 1:
        (k,) = found
        if k in _IBIS:
            return _IBIS[k]
        if m := re.fullmatch(r"decimal\((\d+),(\d+)\)", k):
            return f"decimal({m[1]}, {m[2]})"
        if k == "double":
            return "float64"
    return None


def _values_table(values: Any, names: Sequence[str] | None) -> Table:
    """A table of literal rows (`VALUES (…), (…)`).

    Raises:
        ValueError: A cell or a column the reader does not read.
    """
    import ibis
    import sqlglot.expressions as sge

    rows: list[list[tuple[str, Any]]] = []
    for row in values.expressions:
        cells = row.expressions if isinstance(row, sge.Tuple) else [row]
        rows.append([_literal(c) for c in cells])
    width = {len(r) for r in rows}
    if len(width) != 1:
        raise ValueError("rows of different widths")
    (n,) = width
    names = list(names) if names else [f"col{i + 1}" for i in range(n)]
    if len(names) != n:
        raise ValueError("column names and row width differ")
    types = []
    for i in range(n):
        t = _column_type(r[i][0] for r in rows)
        if t is None:
            raise ValueError(f"column {names[i]}: values Spark coerces to a common type")
        types.append(t)
    schema = ibis.schema(dict(zip(names, types, strict=True)))
    return Table(schema, [tuple(v for _, v in r) for r in rows])


def _alias_names(node: Any) -> tuple[str, list[str]]:
    """The alias of a `VALUES` relation and its column names."""
    alias = node.args.get("alias")
    if alias is None:
        return "", []
    return alias.name, [c.name for c in alias.columns]


def setup(session: Session, stmt: Any) -> str | None:
    """Apply one setup statement (`CREATE … VIEW`, `CREATE TABLE`, `INSERT`,
    `DROP`) to `session`; None where `stmt` is a query, else what it did."""
    import ibis
    import sqlglot.expressions as sge

    if isinstance(stmt, sge.Select | sge.SetOperation):
        return None
    if isinstance(stmt, sge.Drop):
        name = stmt.this.name if stmt.this is not None else ""
        session.tables.pop(session.key(name), None)
        session.changed(name)
        return "drop"
    if isinstance(stmt, sge.Create):
        kind = (stmt.args.get("kind") or "").upper()
        target = stmt.this
        table = target.this if isinstance(target, sge.Schema) else target
        name = table.name
        if stmt.args.get("exists") and session.key(name) in session.tables:
            return "create if not exists"  # the table stays as it was
        session.tables.pop(session.key(name), None)
        session.changed(name)
        if kind not in ("TABLE", "VIEW"):
            return f"create {kind.lower()}"  # a database, a function, …
        body = stmt.expression
        try:
            if session.lost or _qualified(table):
                raise ValueError("a table in another database")
            if isinstance(body, sge.Values):
                session.tables[name] = _values_table(body, _alias_names(body)[1])
            elif (
                isinstance(body, sge.Select)
                and body.args.get("from_") is not None
                and isinstance(body.args["from_"].this, sge.Values)
                and len(body.expressions) == 1
                and isinstance(body.expressions[0], sge.Star)
                and not body.args.get("where")
            ):
                values = body.args["from_"].this
                session.tables[name] = _values_table(values, _alias_names(values)[1])
            elif kind == "TABLE" and isinstance(target, sge.Schema) and body is None:
                cols = {}
                for c in target.expressions:
                    t = (
                        _IBIS.get(c.args["kind"].sql("spark").lower())
                        if c.args.get("kind")
                        else None
                    )
                    if t is None:
                        raise ValueError(f"column {c.name}: a type the reader does not read")
                    if any(
                        not isinstance(k.args.get("kind"), sge.NotNullColumnConstraint)
                        for k in c.args.get("constraints") or []
                    ):  # COLLATE, DEFAULT, GENERATED, …
                        raise ValueError(f"column {c.name}: a constraint the reader does not read")
                    cols[c.name] = t
                session.tables[name] = Table(ibis.schema(cols), [])
            elif isinstance(body, sge.Select | sge.SetOperation):
                session.tables[name] = _query_table(session, body, view=kind == "VIEW")
            else:
                raise ValueError(f"{kind} of another form")
            if kind == "VIEW" and isinstance(target, sge.Schema):
                session.tables[name] = _renamed(session.tables[name], target)
        except Exception:  # noqa: BLE001 - anything unread leaves the table unknown
            session.tables[name] = None
        return f"create {kind.lower()}"
    if isinstance(stmt, sge.Insert) and isinstance(stmt.this, sge.Schema | sge.Table):
        name = session.key(
            stmt.this.this.name if isinstance(stmt.this, sge.Schema) else stmt.this.name
        )
        session.changed(name)
        table = session.tables.get(name)
        if (
            table is None
            or table.reads
            or isinstance(stmt.this, sge.Schema)  # a column list, maybe in another order
            or stmt.args.get("overwrite")
            or not isinstance(stmt.expression, sge.Values)
        ):
            session.tables[name] = None
            return "insert"
        try:
            new = _values_table(stmt.expression, list(table.schema.names))
            for got, want in zip(new.schema.types, table.schema.types, strict=True):
                if not (got == want or (got.is_int32() and want.is_int64())):
                    raise ValueError("a literal of another type than its column")
            table.rows += new.rows
        except Exception:  # noqa: BLE001
            session.tables[name] = None
        return "insert"
    if isinstance(stmt, sge.Use):
        session.lost = True
        session.forget()
        return "use"
    if not _read_only(stmt):
        session.forget()  # EXECUTE IMMEDIATE, a multi-table INSERT, ALTER, …
    return "other"


#: The text of a query (anything else that fails to parse may be a setup).
_QUERY = re.compile(r"\s*(\(|select\b|with\b|values\b|from\b|table\b)", re.I)

#: Statements that change no table.
_READ_ONLY = re.compile(
    r"\s*(show|explain|desc|describe|set|reset|cache|uncache|refresh|analyze)\b", re.I
)


def _read_only(stmt: Any) -> bool:
    import sqlglot.expressions as sge

    if isinstance(stmt, sge.Describe | sge.Set | sge.Show | sge.Cache | sge.Uncache | sge.Refresh):
        return True
    return isinstance(stmt, sge.Command) and bool(_READ_ONLY.match(stmt.sql("spark")))


def _qualified(table: Any) -> bool:
    """Whether a table name names a database other than the default."""
    return bool(table.catalog) or table.db.lower() not in ("", "default")


def _renamed(table: Table | None, target: Any) -> Table | None:
    """A view's `table` under the column list of its name, `CREATE VIEW v(a, b)`."""
    import ibis

    if table is None:
        return None
    names = [c.name for c in target.expressions]
    types = zip(names, table.schema.types, strict=True)
    return replace(table, schema=ibis.schema(dict(types)))


def _query_table(session: Session, body: Any, *, view: bool) -> Table:
    """The table of a query (`CREATE TABLE … AS`, `CREATE VIEW`): the model's
    rows for it, where the lift reads it. A view records what it reads.

    Raises:
        ValueError: SQLGlot's text of the query parses to another tree: its
            Spark generator drops some functions (`parse_json(s)` prints
            as `s`, SG-17), so the text would mean another query.
    """
    import ibis
    import sqlglot as sg

    text = body.sql("spark")
    if sg.parse_one(text, read="spark") != body:
        raise ValueError("SQLGlot's text of the query reads as another query")
    lifted, rows = _lift(session, text, body)  # body is text's tree (checked above)
    values = _evaluate(lifted.plan, rows)
    reads = frozenset(n.lower() for n in rows) if view else frozenset()
    return Table(ibis.schema(dict(lifted.schema.items())), values, reads)


# -- the model's side -----------------------------------------------------------------


class Skip(Exception):
    """The replay cannot judge the query; the message says why."""


def _lift(session: Session, query: str, tree: Any) -> tuple[Any, dict[str, list[tuple]]]:
    """The lift of `query` over the session's tables, and the rows they hold.
    `tree` is `query` as `replay_file` parsed it, read for its table names.

    Raises:
        Skip: The query reads a table the setup did not build.
        Unsupported: The lift refuses it.
    """
    import sqlglot.expressions as sge

    from sverify_spark.sql import lift_spark

    ctes = {c.alias_or_name.lower() for c in tree.find_all(sge.CTE)}
    names = {t.name for t in tree.find_all(sge.Table) if t.name and t.name.lower() not in ctes}
    schemas, rows = {}, {}
    if any(_qualified(t) for t in tree.find_all(sge.Table) if t.name):
        raise Skip("setup: a table in another database")
    for n in sorted(names):
        k = session.key(n)
        table = session.tables.get(k)
        if table is None:
            raise Skip(f"setup: {k} not read" if k in session.tables else f"setup: no table {n}")
        schemas[k], rows[k] = table.schema, table.rows
    return lift_spark(query, schemas, "spark"), rows


def _evaluate(plan: Any, rows: Mapping[str, list[tuple]]) -> list[tuple]:
    """The model's rows of `plan` over `rows` (`Rel.eval`, `substrait-check`).

    Raises:
        LeanRaised: The reference raises.
    """
    from sverify._lean_eval import lean_values, with_tables

    return lean_values(json.dumps(with_tables(plan, rows)))


def _checker_refusal(e: Exception) -> str | None:
    """The message of the checker refusing a plan: its exit 1 with an `error:`
    line (`checker_refusal`); None for any other failure."""
    import subprocess

    from sverify._checker import checker_refusal

    if not (isinstance(e, subprocess.CalledProcessError) and e.returncode == 1):
        return None
    lines = (e.stderr or e.output or "").strip().splitlines()
    if not lines or not lines[-1].startswith("error:"):
        return None
    return str(checker_refusal("--eval", lines[-1]))


def _window_ties(stmt: Any, plan: Any, rows: Mapping[str, list[tuple]]) -> bool:
    """Whether the query `stmt` has a window, and its plan one that reads the
    order of tied rows (`open_choices`) where this data has such ties
    (`Rel.evalChoices` lists no result, `lean_choices`): Spark's golden output
    records one order the model leaves open (ruling 481 C1). A window the lift
    writes itself (`EXCEPT ALL` numbers duplicate rows) gives the same bag in
    any order."""
    import subprocess

    import sqlglot.expressions as sge

    from sverify._lean_eval import lean_choices, with_tables
    from sverify.sql.core import open_choices, parse_plan
    from sverify.sql.core._base import WINDOW_CHOICE, WriterUnsupported

    if stmt.find(sge.Window) is None or '"windowFunction"' not in json.dumps(plan):
        return False
    with contextlib.suppress(WriterUnsupported):
        # A plan the writer's reader does not read is asked of the checker alone.
        if WINDOW_CHOICE not in open_choices(parse_plan(plan).root):
            return False
    try:
        return lean_choices(json.dumps(with_tables(plan, rows))) is None
    except subprocess.CalledProcessError:
        return True  # the checker cannot list the results: no agreement by chance


# -- the golden side ------------------------------------------------------------------

#: Spark's names of the types the lift reads, as Ibis types.
_SPARK_TYPES = {
    "tinyint": "int8",
    "smallint": "int16",
    "int": "int32",
    "bigint": "int64",
    "boolean": "boolean",
    "string": "string",
    "float": "float32",
    "double": "float64",
    "void": "null",
}


def schema_types(text: str) -> list[Any] | None:
    """The column types of a golden `-- !query schema` line
    (`struct<k:int,count(1):bigint>`), as Ibis types; None where a type is
    not one of `_SPARK_TYPES` or a decimal (G1)."""
    import ibis

    text = text.strip()
    if not (text.startswith("struct<") and text.endswith(">")):
        return None
    parts, depth, start, body = [], 0, 0, text[len("struct<") : -1]
    for i, ch in enumerate(body):
        if ch in "<(":
            depth += 1
        elif ch in ">)":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(body[start:i])
            start = i + 1
    if body:
        parts.append(body[start:])
    out = []
    for part in parts:
        t = part.rsplit(":", 1)[-1].strip().lower() if ":" in part else ""
        if m := re.fullmatch(r"decimal\((\d+),\s*(\d+)\)", t):
            out.append(ibis.dtype(f"decimal({m[1]}, {m[2]})"))
        elif t in _SPARK_TYPES:
            out.append(ibis.dtype(_SPARK_TYPES[t]))
        else:
            return None
    return out


def same_types(model: Sequence[Any], spark: Sequence[Any]) -> bool:
    """The lift's column types are Spark's, nullability aside. Spark types a
    bare NULL `void`, where the lift gives it the type around it: the column
    holds NULL either way, which the rows compare."""
    return len(model) == len(spark) and all(
        b.is_null() or a.copy(nullable=True) == b.copy(nullable=True)
        for a, b in zip(model, spark, strict=True)
    )


def cells(text: str, types: Sequence[Any]) -> list[set[Any]] | None:
    """A golden output row as the values each cell may print (G2): NULL, or
    the string `NULL`, for a string cell; None where the text does not split
    into the row's columns (G1)."""
    parts = text.split("\t")
    if len(parts) != len(types):
        return None
    out: list[set[Any]] = []
    for p, t in zip(parts, types, strict=True):
        if t.is_string():
            out.append({None, "NULL"} if p == "NULL" else {p})
        elif p == "NULL":
            out.append({None})
        elif t.is_integer():
            if not re.fullmatch(r"-?\d+", p):
                return None
            out.append({int(p)})
        elif t.is_boolean():
            if p not in ("true", "false"):
                return None
            out.append({p == "true"})
        elif t.is_decimal():
            try:
                out.append({Decimal(p)})
            except InvalidOperation:
                return None
        elif t.is_float64():
            # Java's `Double.toString` (spark-cast-string): `1.0`, `1.0E20`, `-0.0`,
            # `NaN`, `Infinity`.
            if not re.fullmatch(r"-?(\d+\.\d+(E-?\d+)?|Infinity)|NaN", p):
                return None
            out.append({float(p)})
        else:
            return None
    return out


def _same(v: Any, c: Any) -> bool:
    """A model value is a golden cell's: equal, a boolean only to a boolean, and a
    double as `lean_values` prints it, to six decimals, with NaN, the infinities
    and the sign of a zero exact."""
    if isinstance(c, float):
        if not isinstance(v, float):
            return False
        if not (math.isfinite(v) and math.isfinite(c)):
            return repr(v) == repr(c)
        if v == 0 or c == 0:
            return v == c and math.copysign(1, v) == math.copysign(1, c)
        return math.isclose(v, c, rel_tol=1e-6, abs_tol=1e-6)
    return v == c and isinstance(v, bool) == isinstance(c, bool)


def _matches(row: tuple, cand: list[set[Any]]) -> bool:
    return all(any(_same(v, c) for c in cs) for v, cs in zip(row, cand, strict=True))


def _bag(model: Sequence[tuple], golden: Sequence[list[set[Any]]]) -> bool:
    left = list(golden)
    for r in model:
        i = next((i for i, g in enumerate(left) if _matches(r, g)), None)
        if i is None:
            return False
        left.pop(i)
    return not left


def compare(
    model: list[tuple], golden: list[list[set[Any]]], keys: Sequence[int] | None = None
) -> bool:
    """The model's rows are the golden ones: as a bag, and under ORDER BY on
    the output columns `keys` in order (Spark's suite records a sorted
    query's rows in its order). Rows that tie on the keys may come in any
    order, so each run of tied rows is compared as a bag."""
    if len(model) != len(golden):
        return False
    if keys is None:
        return _bag(model, golden)
    start = 0
    for end in range(1, len(model) + 1):
        if end == len(model) or [model[end][k] for k in keys] != [model[start][k] for k in keys]:
            if not _bag(model[start:end], golden[start:end]):
                return False
            start = end
    return True


def _sort_columns(order: Any, names: Sequence[str]) -> list[int] | None:
    """The output columns an ORDER BY sorts on, by position; None where a key
    is no output column (its ties cannot be told apart in the rows)."""
    import sqlglot.expressions as sge

    keys = []
    for o in order.expressions:
        e = o.this
        if isinstance(e, sge.Literal) and not e.is_string and e.this.isdigit():
            i = int(e.this) - 1
            if not 0 <= i < len(names):
                return None
        elif isinstance(e, sge.Column) and not e.table and names.count(e.name) == 1:
            i = names.index(e.name)
        else:
            return None
        keys.append(i)
    return keys


# -- one golden file ------------------------------------------------------------------


def _hash(query: str) -> str:
    return hashlib.sha256(query.encode()).hexdigest()[:16]


#: Settings the lift reads as Spark's defaults, beside the profile's
#: (`sverify_spark.ASSUMES`): GROUP BY reads an output alias and a position.
#: Off them Spark rejects the query, so the profile needn't refuse them.
LIFT_SETTINGS: dict[str, tuple[Any, ...]] = {
    "spark.sql.groupByAliases": (True,),
    "spark.sql.groupByOrdinal": (True,),
    # NULL for a NULL in an empty list, where SQL and Spark's default give FALSE.
    "spark.sql.legacy.nullInEmptyListBehavior": (False,),
}

_SET = re.compile(r"\s*set\s+(spark\.[\w.]+)\s*=\s*(\S+?)\s*;?\s*$", re.I)


def _set_statement(query: str) -> tuple[str, str] | None:
    """The key and value a golden file's `SET k=v` statement sets."""
    m = _SET.match(query)
    return (m[1], m[2]) if m else None


def _off_settings(settings: Mapping[str, str]) -> str | None:
    """The first of `settings` off the value the profile or the lift assumes
    (Q4), as `k=v`."""
    from sverify.engines.plan import settings_of

    expected = {s.name.lower(): s.expected for s in settings_of("spark")}
    expected |= {k.lower(): v for k, v in LIFT_SETTINGS.items()}
    for k, v in settings.items():
        want = expected.get(k.lower())
        got: Any = v.strip().lower()
        got = {"true": True, "false": False}.get(got, got)
        if want is not None and got not in want:
            return f"{k}={v}"
    return None


def _off_profile(root: Path, rel: str) -> str | None:
    """Why the file is outside the Spark profile: its directory, or a `--SET`
    that puts a setting off its assumed value (`_off_settings`)."""
    parts = rel.removeprefix("results/").split("/")
    if len(parts) > 1 and parts[0] in SKIP_DIRS:
        return SKIP_DIRS[parts[0]]
    off = _off_settings(spark_tests._settings(root, rel))
    return f"--SET {off}" if off else None


def replay_file(
    root: Path,
    rel: str,
    control: Mapping[str, bool] | None = None,
    engine: Runner | None = None,
) -> list[dict[str, Any]]:
    """Each query of one golden file, judged (the module's docstring).
    `control` maps a query's line to whether the control reproduced it; None
    judges every query without it (a local run). With `engine`, an agreement
    on rows also records, under `engine`, whether the engine running the
    lowered plan gives the golden rows (`engine_side`)."""
    import sqlglot as sg
    import sqlglot.expressions as sge

    from sverify.plan_json import Unsupported
    from sverify.testing import LeanRaised

    off = _off_profile(root, rel)
    session = Session()
    sets: dict[str, str] = {}  # the file's own SET statements so far
    out: list[dict[str, Any]] = []
    for case in spark_tests.parse(root / rel, rel):
        rec: dict[str, Any] = {"line": case.line, "query": _hash(case.query)}
        if (kv := _set_statement(case.query)) is not None:
            sets[kv[0]] = kv[1]
            continue
        try:
            stmt = sg.parse_one(case.query, read="spark")
        except Exception:  # noqa: BLE001 - SQLGlot's parse errors
            stmt = None
        if stmt is not None and not off and setup(session, stmt) is not None:
            continue
        if stmt is None and not _QUERY.match(case.query):
            session.forget()  # a statement SQLGlot cannot parse may change a table
            continue
        if stmt is not None and not isinstance(stmt, sge.Select | sge.SetOperation):
            continue  # SET, SHOW, DESCRIBE, EXPLAIN, …: no rows to compare
        if off or (now := _off_settings(sets)):
            out.append({**rec, "cls": "skipped", "reason": f"settings: {off or f'SET {now}'}"})
            continue
        if control is not None and not control.get(str(case.line), False):
            out.append(
                {**rec, "cls": "skipped", "reason": "settings: not reproduced by the control"}
            )
            continue
        if _NONDETERMINISTIC.search(case.query):
            out.append({**rec, "cls": "skipped", "reason": "nondeterministic"})
            continue
        if stmt is None:
            out.append(
                {
                    **rec,
                    "cls": "refused",
                    "construct": "SQL SYNTAX (SQLGlot)",
                    **waits_on("SQLGlot cannot parse it"),
                }
            )
            continue
        try:
            lifted, rows = _lift(session, case.query, stmt)
        except Skip as e:
            out.append({**rec, "cls": "skipped", "reason": str(e)})
            continue
        except Unsupported as e:
            construct = e.construct or type(e).__name__
            refused = {"cls": "refused", "construct": construct, **waits_on(str(e), e.issue)}
            out.append({**rec, **refused})
            continue
        except Exception as e:  # noqa: BLE001 - the lift failing is a finding
            out.append({**rec, "cls": "disagree", "reason": f"lift: {type(e).__name__}: {e}"[:200]})
            continue
        error = case.error
        if error is not None and _ANALYSIS.match(case.output):
            # Spark rejects the text before it runs: no data makes it agree.
            out.append({**rec, "cls": "disagree", "reason": f"Spark rejects it: {error}"[:200]})
            continue
        if error is not None and error not in RAISES:
            out.append({**rec, "cls": "skipped", "reason": f"error: {error}"})
            continue
        try:
            model = _evaluate(lifted.plan, rows)
        except LeanRaised as e:
            ok = error in RAISES and _issue(e) in RAISES[error][1]
            out.append(
                {**rec, "cls": "agree" if ok else "disagree", "reason": f"raises: {e}"[:200]}
            )
            continue
        except Exception as e:  # noqa: BLE001 - the checker failing on the plan
            if (refusal := _checker_refusal(e)) is not None:
                # As DuckDB's replay classes it (ruling 481 K2).
                out.append({**rec, "cls": "refused", "construct": "checker", **waits_on(refusal)})
            else:
                out.append({**rec, "cls": "skipped", "reason": f"checker: {type(e).__name__}"})
            continue
        if _window_ties(stmt, lifted.plan, rows):
            out.append(
                {**rec, "cls": "skipped", "reason": "ties: a window reads the order of tied rows"}
            )
            continue
        if error is not None:
            out.append({**rec, "cls": "disagree", "reason": f"Spark raises {error}, the model not"})
            continue
        types = list(lifted.schema.types)
        spark_types = schema_types(case.schema)
        if spark_types is None:
            out.append({**rec, "cls": "skipped", "reason": "unparsed: schema"})  # G1
            continue
        if not same_types(types, spark_types):
            out.append({**rec, "cls": "disagree", "reason": f"schema: {case.schema}"[:200]})
            continue
        if any(isinstance(v, str) and ("\t" in v or "\n" in v) for r in model for v in r):
            out.append({**rec, "cls": "skipped", "reason": "ambiguous text"})  # G3
            continue
        lines = case.output.split("\n") if case.output else []
        golden = [cells(line, types) for line in lines]
        if any(g is None for g in golden):
            out.append({**rec, "cls": "skipped", "reason": "unparsed"})  # G1
            continue
        order = stmt.args.get("order")
        keys = None if order is None else _sort_columns(order, list(lifted.schema.names))
        if order is not None and keys is None:
            out.append(
                {**rec, "cls": "skipped", "reason": "ties: ORDER BY a key not in the output"}
            )
            continue
        expected = [g for g in golden if g is not None]
        ok = compare(model, expected, keys)
        if ok:
            ambiguous = any(len(c) > 1 for g in golden if g for c in g)
            ran = {}
            if engine is not None:
                tables = {k: t for k in rows if (t := session.tables[k]) is not None}
                ran = {"engine": engine_side(engine, lifted.plan, tables, expected, keys)}
            out.append({**rec, "cls": "agree", **({"ambiguous": True} if ambiguous else {}), **ran})
        else:
            out.append(
                {**rec, "cls": "disagree", "reason": f"{len(model)} rows, golden {len(golden)}"}
            )
    return out


# -- the control: sverify's Spark session reproduces the golden output ------------------

#: Settings of the control's session beside sverify's. Spark 4.3 reads its own
#: `ASOF JOIN` only with this one, and no SQL sverify writes reads it
#: (spark-asof-join-scan, ruling 440), so `SPARK_CONF` leaves it alone: the
#: control turns it on to reproduce the golden results of the `join-asof-*` files.
CONTROL_CONF = {"spark.sql.join.asofJoin.enabled": "true"}


def control(root: Path, names: Sequence[str]) -> dict[str, dict[str, bool]]:
    """For each golden file, whether a session with sverify's `SPARK_CONF`
    (and `CONTROL_CONF`) reproduces each query's golden output (H1). Needs a
    JVM: homelab."""
    import tempfile

    from pyspark.sql import SparkSession

    from sverify_spark.dialect import SPARK_CONF

    found: dict[str, dict[str, bool]] = {}
    for rel in names:
        with tempfile.TemporaryDirectory(prefix="spark-replay-") as tmp:
            b = SparkSession.builder.appName("sverify-spark-replay")
            conf = {
                **spark_tests.SUITE_CONF,
                **SPARK_CONF,
                **CONTROL_CONF,
                "spark.sql.warehouse.dir": f"{tmp}/warehouse",
            }
            for k, v in conf.items():
                b = b.config(k, v)
            spark = b.getOrCreate()
            try:
                found[rel] = {
                    str(c.line): spark_tests._output(spark, c.query) == spark_tests._expected(c)
                    for c in spark_tests.parse(root / rel, rel)
                }
            finally:
                spark.stop()
    return found


# -- the engine side: Spark runs the lowered plan -------------------------------------

#: Runs a lifted plan over the setup's tables and gives the engine's rows.
Runner = Callable[[Any, Mapping[str, "Table"]], list[tuple]]


def spark_runner(spark: Any) -> Runner:
    """A `Runner` on `spark`: the plan as Lean writes it back out, lowered to
    Spark SQL and run by `sverify_spark.engine.run`, as `sverify.engines.run`
    runs a verified plan on Spark."""
    import pyarrow as pa

    from sverify.engine import written_plan
    from sverify_spark.engine import run

    def go(plan: Any, tables: Mapping[str, Table]) -> list[tuple]:
        arrow = {
            k: pa.Table.from_pylist(
                [dict(zip(t.schema.names, r, strict=True)) for r in t.rows],
                schema=t.schema.to_pyarrow(),
            )
            for k, t in tables.items()
        }
        got = run(written_plan(json.dumps(plan)), arrow, spark, finite=False)
        return list(zip(*(c.to_pylist() for c in got.columns), strict=True))

    return go


def engine_side(
    run: Runner,
    plan: Any,
    tables: Mapping[str, Table],
    golden: list[list[set[Any]]],
    keys: Sequence[int] | None,
) -> str:
    """`agree` if the engine's rows of `plan` are the golden ones, else why
    not: `disagree: …`, `refused: …` (the lowering or the engine refuses the
    plan) or `raises: …`."""
    from sverify.engines import UnsupportedError

    try:
        got = run(plan, tables)
    except UnsupportedError as e:
        return f"refused: {str(e).splitlines()[0]}"[:160]
    except Exception as e:  # noqa: BLE001 - the engine failing is a finding
        # Py4J's text names its call ids, which change from run to run: keep
        # the Java exception's class, where the text has one.
        java = re.search(r"\bjava\.[\w.]+(?:Error|Exception)\b", str(e))
        name = e.name if isinstance(e, _Raised) else type(e).__name__
        return f"raises: {name}{f': {java[0]}' if java else ''}"
    if compare(got, golden, keys):
        return "agree"
    return f"disagree: {len(got)} rows, golden {len(golden)}"


def _session_for_replay() -> Any:
    """A local Spark session with the suite's and sverify's settings, as the
    control runs (`control`)."""
    import tempfile

    from pyspark.sql import SparkSession

    from sverify_spark.dialect import SPARK_CONF

    b = SparkSession.builder.appName("sverify-spark-replay")
    conf = {
        **spark_tests.SUITE_CONF,
        **SPARK_CONF,
        **CONTROL_CONF,
        "spark.sql.warehouse.dir": f"{tempfile.mkdtemp(prefix='spark-replay-')}/warehouse",
    }
    for k, v in conf.items():
        b = b.config(k, v)
    return b.getOrCreate()


_TRACKED = re.compile(r" \(#\d+\)$")


def _untracked(verdict: str | None) -> str | None:
    """An engine outcome without the issue a stored one names (` (#3298)`)."""
    return None if verdict is None else _TRACKED.sub("", verdict)


class _Raised(Exception):
    """An engine's error whose text was read before its JVM stopped."""

    def __init__(self, name: str, text: str) -> None:
        super().__init__(text)
        self.name = name


class _FreshAfterRaise:
    """A `Runner` on a Spark session that starts a new JVM after the engine
    raises: an `OutOfMemoryError` (#3298) leaves the JVM's heap spent, and
    the queries after it would raise too, on a runner with less memory."""

    def __init__(self) -> None:
        self.spark = _session_for_replay()

    def run(self, plan: Any, tables: Mapping[str, Table]) -> list[tuple]:
        from sverify.engines import UnsupportedError

        try:
            return spark_runner(self.spark)(plan, tables)
        except UnsupportedError:
            raise  # the lowering refused: nothing ran on Spark
        except Exception as e:
            # Py4J reads an error's text from the JVM: read it before the JVM
            # stops, and raise it under the error's own name.
            text = str(e)
            self.stop()
            self.spark = _session_for_replay()
            raise _Raised(type(e).__name__, text) from None

    def stop(self) -> None:
        """Stop the session and the JVM behind it."""
        from pyspark import SparkContext

        self.spark.stop()
        gateway = SparkContext._gateway
        if gateway is not None:
            gateway.shutdown()
            SparkContext._gateway = SparkContext._jvm = None


def engine_changes(
    found: Mapping[str, Mapping[str, str]], stored: Mapping[str, Mapping[str, str]]
) -> list[str]:
    """What fails the engine side's gate: an agreement Spark no longer gives,
    or a query that agreed in the model and now disagrees or raises on Spark.
    A refusal of the lowering is no finding, as the model side's refusals. A
    stored agreement the replay of its file no longer gives is lost too."""
    fails = []
    for rel, lines in found.items():
        old = stored.get(rel, {})
        for line in sorted(old.keys() | lines.keys()):
            was = _untracked(old.get(line))
            now = lines.get(line, replay_ledger.GONE)
            new = now != was and not now.startswith(("agree", "refused", replay_ledger.GONE))
            if new or (was == "agree" and now != "agree"):
                fails.append(f"{_area(rel)}:{line}: engine {was} -> {now}")
    return fails


# -- the ledgers ----------------------------------------------------------------------


def _area(rel: str) -> str:
    return rel.removeprefix("results/").removesuffix(".sql.out").replace("/", "__")


def ledger(rel: str, results: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "spark": spark_tests.TAG,
        "source": f"{spark_tests.URL}{rel}",
        "license": "Apache-2.0",
        "file": rel,
        "summary": replay_ledger.counts(results, OUTCOMES, "cls"),
        "agree_ambiguous": sum(1 for r in results if r.get("ambiguous")),
        "results": results,
    }


def refused_by(results: Iterable[Mapping[str, Any]]) -> collections.Counter[str]:
    """The refusals by what they wait on: `#866`, `SG-12` or `design`."""
    by: collections.Counter[str] = collections.Counter()
    for r in results:
        if r["cls"] == "refused":
            if "issue" in r:
                by[f"#{r['issue']}"] += 1
            else:
                by[r.get("upstream") or ("design" if "design" in r else "nothing")] += 1
    return by


def _by_text(by: collections.Counter[str]) -> str:
    return ", ".join(f"{k} {v}" for k, v in by.most_common())


def write_summary(ledgers: Mapping[str, dict[str, Any]], readme: Path = README) -> None:
    """`summary_lines` between `readme`'s `replay` markers."""
    generated.write_block(readme, "replay", summary_lines(ledgers, readme))


def summary_lines(ledgers: Mapping[str, dict[str, Any]], readme: Path = README) -> list[str]:
    """The totals against every query of the golden files (H4) and a row per
    file with a decided query, linked from `readme`."""
    total: collections.Counter[str] = collections.Counter()
    reasons: collections.Counter[str] = collections.Counter()
    waits: collections.Counter[str] = collections.Counter()
    for led in ledgers.values():
        total.update(led["summary"])
        waits.update(refused_by(led["results"]))
        for r in led["results"]:
            if r["cls"] == "skipped":
                reasons[r["reason"].split(":")[0]] += 1
    n = sum(total.values())
    ambiguous = sum(led.get("agree_ambiguous", 0) for led in ledgers.values())
    lines = [
        f"Totals over {n} queries of Spark's `{spark_tests.TAG}` golden files: "
        + ", ".join(f"{total[k]} {k}" for k in OUTCOMES)
        + "; skipped by reason: "
        + ", ".join(f"{k} {v}" for k, v in reasons.most_common())
        + f"; refused by what each waits on: {_by_text(waits)}"
        + f". {ambiguous} of the agreements {'rests' if ambiguous == 1 else 'rest'} on a cell"
        + " whose text is ambiguous"
        + " (a string `NULL`)."
        + _engine_text(),
        "",
        *replay_ledger.table(OUTCOMES, "File", ["Refused by"]),
    ]
    for area, led in sorted(ledgers.items()):
        s = led["summary"]
        if s["agree"] or s["disagree"]:
            link = os.path.relpath(LEDGERS / f"{area}.json", readme.parent)
            by = _by_text(refused_by(led["results"]))
            row = " | ".join(str(s[k]) for k in OUTCOMES)
            lines.append(f"| [{area}]({link}) | {row} | {by} |")
    return lines


def _engine_text() -> str:
    """The summary's sentence on the engine side, from `engine.json`."""
    if not ENGINE.exists():
        return ""
    ran = [v for lines in json.loads(ENGINE.read_text()).values() for v in lines.values()]
    kinds = collections.Counter(v.split(":")[0] for v in ran)
    rest = ", ".join(f"{k} {n}" for k, n in kinds.most_common() if k != "agree")
    return (
        f" Spark, running the lowered plan, gives the golden rows for {kinds['agree']}"
        f" of the {len(ran)} agreements on rows ([engine.json]"
        f"({os.path.relpath(ENGINE, README.parent)})){f'; {rest}' if rest else ''}."
    )


def changes(fresh: Mapping[str, dict[str, Any]]) -> tuple[list[str], list[str], list[str]]:
    """What fails the gate (a query that agreed and no longer does, a new
    disagreement), what only drifted, and the agreements gained (`replay_ledger.changes`)."""
    return replay_ledger.changes(
        fresh,
        LEDGERS,
        entries=lambda led: {(r["line"], r["query"]): r for r in led["results"]},
        name=lambda area, key: f"{area}:{key[0]}",
        field="cls",
    )


def golden_files(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in (root / "results").rglob("*.sql.out"))


def main(argv: Sequence[str] | None = None) -> int:
    replay_ledger.pin_utc()
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("files", nargs="*", help="golden files under results/, without .sql.out")
    ap.add_argument("--write", action="store_true", help="rewrite the ledgers and the summary")
    ap.add_argument(
        "--write-summary",
        action="store_true",
        help="rewrite the facts README's block from the stored ledgers, not replaying",
    )
    ap.add_argument(
        "--check",
        action="store_true",
        help="compare with the ledgers (with --control: with control.json)",
    )
    ap.add_argument("--control", action="store_true", help="run the control (needs a JVM)")
    ap.add_argument("--no-control", action="store_true", help="judge without control.json")
    ap.add_argument(
        "--engine",
        action="store_true",
        help="run each agreement's lowered plan on Spark (needs a JVM); "
        "with --write, write engine.json; with --check, compare with it",
    )
    args = ap.parse_args(argv)
    if args.write_summary:
        stored = stored_ledgers()
        write_summary(stored)
        print(json.dumps(replay_ledger.summary(stored, OUTCOMES)))
        return 0
    root = spark_tests.fetch()
    rels = [f"results/{f}.sql.out" for f in args.files] or golden_files(root)
    if args.engine:
        return _engine_main(root, rels, write=args.write, check=args.check)
    if args.control:
        found = control(root, rels)
        stored = json.loads(CONTROL.read_text()) if CONTROL.exists() else {}
        if args.check:  # the live comparison: Spark still gives what control.json says
            moved = [
                f"{_area(rel)}:{line}: control {was} -> {now}"
                for rel, lines in found.items()
                for line in sorted(stored.get(rel, {}).keys() | lines.keys())
                if (was := stored.get(rel, {}).get(line)) != (now := lines.get(line))
            ]
            print("\n".join(moved) or f"control: {len(found)} file(s) as control.json says")
            return 1 if moved else 0
        LEDGERS.mkdir(parents=True, exist_ok=True)
        CONTROL.write_text(json.dumps({**stored, **found}, indent=1, sort_keys=True) + "\n")
        n = sum(len(v) for v in found.values())
        print(f"control: {sum(sum(v.values()) for v in found.values())} of {n} reproduced")
        return 0
    stored_control = json.loads(CONTROL.read_text()) if CONTROL.exists() else {}
    fresh = {}
    for rel in rels:
        ctl = None if args.no_control else stored_control.get(rel, {})
        fresh[_area(rel)] = ledger(rel, replay_file(root, rel, ctl))
    print(json.dumps(replay_ledger.summary(fresh, OUTCOMES)))
    fails, notes, better = changes(fresh)
    if args.write:
        LEDGERS.mkdir(parents=True, exist_ok=True)
        for area, led in fresh.items():
            (LEDGERS / f"{area}.json").write_text(json.dumps(led, indent=1) + "\n")
        write_summary(stored_ledgers())
    if notes:
        print(f"{len(notes)} change(s) the ledgers take when rewritten")
    if args.check:
        replay_ledger.warn_unstored(better, replay_ledger.regen("spark-ledgers"))
    if fails:
        print("\n".join(fails[:50]))
        if args.check:
            return 1
    return 0


def _engine_main(root: Path, rels: Sequence[str], *, write: bool, check: bool) -> int:
    stored_control = json.loads(CONTROL.read_text()) if CONTROL.exists() else {}
    stored = json.loads(ENGINE.read_text()) if ENGINE.exists() else {}
    jvm = _FreshAfterRaise()
    try:
        found = {}
        for rel in rels:
            res = replay_file(root, rel, stored_control.get(rel, {}), jvm.run)
            found[rel] = {str(r["line"]): r["engine"] for r in res if "engine" in r}
    finally:
        jvm.stop()
    n = sum(len(v) for v in found.values())
    agree = sum(v == "agree" for lines in found.values() for v in lines.values())
    print(f"engine: Spark gives the golden rows for {agree} of {n} agreements")
    for rel, lines in found.items():
        for line, v in lines.items():
            if v != "agree":
                print(f"{_area(rel)}:{line}: {v}")
    if write:
        # A stored outcome keeps the issue it names while the outcome stays.
        for rel, lines in found.items():
            for line, now in lines.items():
                old = stored.get(rel, {}).get(line)
                if old is not None and _untracked(old) == now:
                    lines[line] = old
        # A replayed file replaces its stored entries, also when it now has none.
        merged = {rel: lines for rel, lines in {**stored, **found}.items() if lines}
        ENGINE.write_text(json.dumps(merged, indent=1, sort_keys=True) + "\n")
        write_summary(stored_ledgers())
    fails = engine_changes(found, stored)
    if fails:
        print("\n".join(fails[:50]))
        if check:
            return 1
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130) from None
