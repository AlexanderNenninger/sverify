"""Plans evaluated by Lean: `Rel.eval` (`lean_rows`, `lean_values`) and
`Rel.evalChoices` (`lean_choices`) on plans whose tables are inlined as
virtual tables (`inline_tables`), and the rows the checker prints read back.
The oracle of the tests and of the counterexample search.

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release.
"""

from __future__ import annotations

import base64
import copy
import datetime as dt
import json
import math
import re
import subprocess
from collections.abc import Callable, Iterator, Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sverify._checker import decode_double, run_checker
from sverify._decimals import scaled
from sverify._plan_read import holds_opaque, objects

EPOCH = dt.datetime(1970, 1, 1)


def decimal_literal(v: Decimal, precision: int = 38, scale: int | None = None) -> dict:
    """A Substrait decimal literal: the unscaled integer, 16 bytes little-endian.
    Without a `scale`, the value's own; with one, rounded half away from zero."""
    if scale is None:
        exponent = v.as_tuple().exponent
        scale = max(0, -exponent) if isinstance(exponent, int) else 0
    unscaled = int(scaled(v, scale).to_integral_value(rounding=ROUND_HALF_UP))
    value = base64.b64encode(unscaled.to_bytes(16, "little", signed=True)).decode()
    return {"literal": {"decimal": {"value": value, "precision": precision, "scale": scale}}}


def _micros(v: dt.datetime) -> int:
    """A datetime's microseconds since the epoch, an aware one's at UTC."""
    epoch = EPOCH if v.tzinfo is None else EPOCH.replace(tzinfo=dt.UTC)
    return (v - epoch) // dt.timedelta(microseconds=1)


def literal(v: object) -> dict:
    if isinstance(v, Decimal):
        return decimal_literal(v)
    if v is None:
        return {"literal": {"null": {"i64": {}}}}
    if isinstance(v, bool):
        return {"literal": {"boolean": v}}
    if isinstance(v, int):
        return {"literal": {"i64": str(v)}}
    if isinstance(v, str):
        return {"literal": {"string": v}}
    if isinstance(v, dt.datetime):
        tag = "precisionTimestamp" if v.tzinfo is None else "precisionTimestampTz"
        return {"literal": {tag: {"precision": 6, "value": str(_micros(v))}}}
    if isinstance(v, dt.date):
        return {"literal": {"date": (v - EPOCH.date()).days}}
    if isinstance(v, dt.time):
        micros = ((v.hour * 60 + v.minute) * 60 + v.second) * 1_000_000 + v.microsecond
        return {"literal": {"precisionTime": {"precision": 6, "value": str(micros)}}}
    if isinstance(v, float):
        # Raw values (D31): -0.0 keeps its sign, as the text `-0.0`; a negative NaN is NaN.
        if math.isfinite(v):
            return {"literal": {"fp64": "-0.0" if str(v) == "-0.0" else v}}
        text = "NaN" if math.isnan(v) else "Infinity" if v == math.inf else "-Infinity"
        return {"literal": {"fp64": text}}
    if isinstance(v, list):
        # Elements are literals without the `literal` key.
        if not v:
            return {"literal": {"emptyList": {"type": {"i64": {}}}}}
        return {"literal": {"list": {"values": [literal(x)["literal"] for x in v]}}}
    if isinstance(v, dict):
        # A struct is its fields, in order (`docs/nested-values.md`).
        return {"literal": {"struct": {"fields": [literal(x)["literal"] for x in v.values()]}}}
    raise TypeError(f"no literal for {v!r}")


def _nanos(t: dict) -> bool:
    """Whether the column type `t` is a timestamp in nanoseconds (D61)."""
    body = t.get("precisionTimestamp") or t.get("precisionTimestampTz")
    return isinstance(body, dict) and body.get("precision") == 9


def typed_code(t: dict, v: int) -> dict:
    """An integer given as a column's code: a timestamp's count in its
    column's unit (microseconds, or nanoseconds at precision 9, ruling 457), a
    time's microseconds, a date's days, a double's code
    (`core/Sverify/Core/Float.lean`), a decimal's unscaled integer; an integer
    elsewhere. The model's values have their kinds, so a code alone is an
    integer (#923)."""
    if "precisionTimestamp" in t or "timestamp" in t or "precisionTimestampTz" in t:
        if _nanos(t):
            tag = "precisionTimestampTz" if "precisionTimestampTz" in t else "precisionTimestamp"
            return {"literal": {tag: {"precision": 9, "value": str(v)}}}
        return {"literal": {"precisionTimestamp": {"precision": 6, "value": str(v)}}}
    if "date" in t:
        return {"literal": {"date": v}}
    if "precisionTime" in t or "time" in t:
        return {"literal": {"precisionTime": {"precision": 6, "value": str(v)}}}
    if "fp64" in t or "fp32" in t:
        return literal(decode_double(v))
    if "decimal" in t:
        d = t["decimal"]
        value = base64.b64encode(v.to_bytes(16, "little", signed=True)).decode()
        return {
            "literal": {
                "decimal": {
                    "value": value,
                    "precision": d.get("precision", 38),
                    "scale": d.get("scale", 0),
                }
            }
        }
    return literal(v)


def _typed(t: object, names: Iterator[str]) -> Callable[[object], dict]:
    """How to write a value of the Substrait type `t` (a `baseSchema` type) as a
    literal, without the `literal` key: a NULL, an empty list and a list's or a
    struct's elements take their type from `t`, not from the Python value.
    `names` goes on from `t`'s own name in the schema's `names` (depth first):
    it gives a struct's field names, by which a dict is read. Built once per
    column, so each value costs one call."""
    if not isinstance(t, dict) or len(t) != 1:
        return lambda v: literal(v)["literal"]
    ((kind, body),) = t.items()
    bare = {k: x for k, x in body.items() if k != "nullability"}

    def null() -> dict:
        # New each time: callers may change a plan's literals in place. A
        # scalar type's body is flat (a precision, a scale).
        return {"null": {kind: copy.deepcopy(bare) if kind in ("list", "struct") else dict(bare)}}

    if kind == "list":
        elem = _typed(body["type"], names)

        def lst(v: object) -> dict:
            if v is None:
                return null()
            if not isinstance(v, list):
                return literal(v)["literal"]
            if not v:
                return {"emptyList": {"type": copy.deepcopy(body["type"])}}
            return {"list": {"values": [elem(x) for x in v]}}

        return lst
    if kind == "struct":
        keys, fs = [], []
        for f in body["types"]:
            keys.append(next(names, ""))  # a field's name, then its type's names
            fs.append(_typed(f, names))

        def struct(v: object) -> dict:
            if v is None:
                return null()
            if not isinstance(v, (dict, tuple)):
                return literal(v)["literal"]
            # A dict by its field names, a tuple in the fields' order.
            vs = [v[k] for k in keys] if isinstance(v, dict) else v
            return {"struct": {"fields": [f(x) for f, x in zip(fs, vs, strict=True)]}}

        return struct

    nanos = _nanos(t)

    def scalar(v: object) -> dict:
        if v is None:
            return null()
        if kind == "decimal" and isinstance(v, Decimal):
            return decimal_literal(v, body.get("precision", 38), body.get("scale", 0))["literal"]
        if isinstance(v, int) and not isinstance(v, bool):
            # A value given by its code takes its column's kind (#923).
            return typed_code(t, v)["literal"]
        if nanos and isinstance(v, dt.datetime):
            # A nanosecond column's cell is a count of nanoseconds (ruling 457); a
            # pandas `Timestamp`, as Arrow gives a `timestamp[ns]` value, keeps its own.
            ns = _micros(v) * 1000 + getattr(v, "nanosecond", 0)
            return typed_code(t, ns)["literal"]
        return literal(v)["literal"]

    return scalar


#: The rows of each table, by name: tuples of the read's columns, or mappings
#: from column name to value (`inline_tables`).
Rows = Mapping[str, Sequence[Sequence[object]] | Sequence[Mapping[str, Any]]]


def inline_tables(plan: dict, rows: Rows) -> dict:
    """Replace the reads of the tables in `rows` by virtual tables (in place).

    A row is a tuple of the columns the read lists (its `baseSchema`), in
    order, or a mapping from column name to value, of which the read's
    columns are taken: a plan may read fewer columns than the table has.
    Each value takes its column's type, so a NULL, an empty list or a
    decimal is of the column's type."""

    # The reads first: the virtual tables written in their place hold
    # literals only, and the walk need not go into them.
    for node in [o for o in objects(plan) if "namedTable" in o]:
        _inline(node, rows)
    return plan


def _inline(node: dict, rows: Rows) -> None:
    """Replace the read `node` by a virtual table of its table's `rows`."""
    name = ".".join(node.pop("namedTable")["names"])
    schema = node.get("baseSchema", {})
    types = schema.get("struct", {}).get("types", [])
    # The model holds no value of an opaque column, so the reference
    # evaluates no plan that reads a table with one.
    if any(holds_opaque(t) for t in types):
        raise TypeError(
            f"the reference evaluator reads no opaque column (binary, map, ...): {name}"
        )
    # Each column's name, then its writer, which reads its
    # struct fields' names from the rest.
    it = iter(schema.get("names", []))
    columns, writers = [], []
    for t in types:
        columns.append(next(it, ""))
        writers.append(_typed(t, it))

    def fields(row: Sequence[object] | Mapping[str, object]) -> list[dict]:
        # A tuple first: the `Mapping` check is the slower one.
        if not isinstance(row, (tuple, list)) and isinstance(row, Mapping):
            row = [row[c] for c in columns]
        elif types and len(row) != len(types):
            raise ValueError(
                f"a row of {name} has {len(row)} values, and the plan reads "
                f"{len(types)} columns ({', '.join(columns)}): give the rows "
                "as mappings from column name to value"
            )
        if not types:
            return [literal(v) for v in row]
        # Of the read's arity, as checked above.
        return [{"literal": w(v)} for w, v in zip(writers, row, strict=False)]

    node["virtualTable"] = {"expressions": [{"fields": fields(r)} for r in rows[name]]}


def with_tables(plan: object, rows: Rows) -> object:
    """`plan` with the reads of the tables in `rows` replaced by virtual
    tables, as `inline_tables` does, as a new plan: one pass, where a copy
    of the plan (through JSON) and `inline_tables` took three. Lists and
    dicts are new; strings and numbers are shared with `plan`."""
    if isinstance(plan, dict):
        if "namedTable" not in plan:
            return {k: with_tables(v, rows) for k, v in plan.items()}
        out = {k: with_tables(v, rows) for k, v in plan.items() if k != "namedTable"}
        return inline_tables({**out, "namedTable": plan["namedTable"]}, rows)
    if isinstance(plan, list):
        return [with_tables(v, rows) for v in plan]
    return plan


def _checked(plan_json: str, flags: tuple[str, ...] = ()) -> str:
    code, out, err = run_checker(flags, plan_json)
    if code != 0:
        raise subprocess.CalledProcessError(code, "substrait-check", out, err)
    return out


def lean_rows(plan_json: str) -> list[tuple]:
    """The rows `Rel.eval` gives for a plan with only virtual tables, in
    Lean's order. Doubles, timestamps and dates come back as their integer
    codes (`core/Sverify/Core/Float.lean`); doubles are refused. The plan is a front end's or a
    written one, as for every function here."""
    return parse_rows(_checked(plan_json, ("--rows",)))


class LeanRaised(Exception):
    """The portable semantics raises on a row of the plan (`Expr.evalP`), where `Rel.eval`
    goes on with a value (`NULL`, or an integer outside the type)."""


def lean_raises(plan_json: str) -> str | None:
    """The first error the portable semantics raises anywhere in the plan (`--raises`:
    filters, projections, joins on the pairs the hash join tests, and
    aggregates); None where it finds none. That is no proof that the plan does not
    raise: a join condition that raises only on a pair without matching keys is
    missed (#4441 W27), where an engine may skip the pair too (ruling 164).
    A plan the checker refuses to evaluate raises here: a refusal is not "no
    error" (#6850)."""
    return _checked(plan_json, ("--raises",)).strip() or None


def lean_assumed(plan_json: str) -> str | None:
    """The first assumed issue (`Issue.assumed`) the plan as written runs into
    on its virtual tables, by `Expr.issues` and the groups' true sums
    (`--assumed`, `Rel.HasIssue`); None where it runs into none. The oracle of
    `Report._check_assumed`'s tests (#2018)."""
    return _checked(plan_json, ("--assumed",)).strip() or None


def lean_may_raise(plan_json: str) -> str | None:
    """The first assumed issue an engine may raise on the plan's virtual
    tables (`--may-raise`): `lean_assumed`'s, and where some order of an
    aggregate's finite doubles overflows (`Measure.finiteMayOverflow`, ruling
    417), which an engine may raise though the portable semantics has a value. None
    where there is none. The oracle that accepts a run's raise of `infinite`.
    Dev-only: `sverify_dev.checked` reads it, and a checker without the mode
    raises its usage error here."""
    return _checked(plan_json, ("--may-raise",)).strip() or None


def lean_values(plan_json: str, rows_only: bool = False, codes: bool = False) -> list[tuple]:
    """Like `lean_rows`, but reads doubles too, which Lean prints with six
    decimals and a `d` (so only approximately). With `codes`, the checker
    prints each double as its integer code instead (`--rows-codes`), as
    `lean_rows` reads them: decode one with `decode_double`, and nothing is
    lost. The rows are `Rel.eval`'s,
    which has a value where the portable semantics raises: that raises `LeanRaised`
    (exported by `sverify.testing`), for a raise in a filter, a projection, an
    aggregate or a window's aggregate on its frame (`--raises`). A join's
    condition is checked on the pairs the checker's hash join tests only, so a
    raise on a pair without matching keys can be missed. Every error it raises
    is the portable profile's. `rows_only` leaves that check out."""
    if not rows_only and (err := lean_raises(plan_json)) is not None:
        raise LeanRaised(err)
    flags = ("--rows-codes",) if codes else ("--rows",)
    return parse_rows(_checked(plan_json, flags), doubles=not codes)


def lean_choices(plan_json: str) -> list[list[tuple]] | None:
    """The rows `Rel.evalChoices` gives for a plan with only virtual tables:
    each cell `("v", value)`, `("any", [value, …])` (a pick that ties),
    `("concat", sep, [[str, …], …])` or `("collect", [[value, …], …])` (the
    tie classes of `STRING_AGG` or `collect`, each in any order). None where
    the data leaves a choice Lean does not list (ties in a window or at a
    `FETCH`). Doubles as `lean_values` reads them (D24, #679)."""

    code, out, err = run_checker(("--eval-choices",), plan_json)
    if code != 0:
        raise subprocess.CalledProcessError(code, "substrait-check", out, err)
    rows = json.loads(out)["rows"]
    if rows is None:
        return None

    def val(text: str) -> object:
        return _parse_row(f"({text})", doubles=True)[0]

    def cell(c: dict) -> tuple:
        if "v" in c:
            return ("v", val(c["v"]))
        if "any" in c:
            return ("any", [val(x) for x in c["any"]])
        if "concat" in c:
            k = c["concat"]
            return ("concat", k["sep"], [[val(x) for x in cls] for cls in k["classes"]])
        return ("collect", [[val(x) for x in cls] for cls in c["collect"]])

    return [[cell(c) for c in row] for row in rows]


def _equal(a: object, b: object) -> bool:
    return a == b


def _candidates(
    rows: Sequence[Sequence[object]], choices: Sequence[Sequence[tuple]]
) -> list[Sequence[int]] | None:
    """For each row, the choice rows that agree with it on the columns every
    choice row fixes to one value: the only ones `row_ok` can accept when
    values compare by `==`. None where a value is not hashable."""
    width = len(choices[0]) if choices else 0
    keyed = [k for k in range(width) if all(len(c) == width and c[k][0] == "v" for c in choices)]
    index: dict[tuple, list[int]] = {}
    try:
        for j, c in enumerate(choices):
            index.setdefault(tuple(c[k][1] for k in keyed), []).append(j)
        return [
            index.get(tuple(got[k] for k in keyed), []) if len(got) == width else [] for got in rows
        ]
    except TypeError:  # a list or another unhashable value
        return None


def allows_rows(
    rows: Sequence[Sequence[object]],
    choices: Sequence[Sequence[tuple]],
    same: Callable[[object, object], bool] = _equal,
) -> bool:
    """Whether `rows`, as a multiset, are one result `choices` allows
    (`lean_choices`): a one-to-one matching of rows to choice rows, each
    cell one of its values. `same` compares two values (doubles to some
    precision, for one). The matching is `Relation.Near`'s (`Lipschitz.lean`):
    rows that tie on the exact columns pair up whatever order their doubles
    sort in.

    What the oracle accepts is allowed by the portable semantics
    (`Rel.evalChoices_allowed`) for plans without an ordered aggregate (`FIRST`,
    `LAST`, `STRING_AGG`, `collect`, `MODE`); for the others it is tested
    (`docs/trusted-base.md`)."""

    def seq_ok(got: Sequence[object], classes: Sequence[Sequence[object]]) -> bool:
        pos = 0
        for cls in classes:
            part = list(got[pos : pos + len(cls)])
            pos += len(cls)
            if len(part) != len(cls):
                return False
            left = list(cls)
            for g in part:
                i = next((i for i, c in enumerate(left) if same(g, c)), None)
                if i is None:
                    return False
                left.pop(i)
        return pos == len(got)

    def concat_ok(got: object, sep: str, classes: Sequence[Sequence[object]]) -> bool:
        if not isinstance(got, str):
            return got is None and not classes
        # The strings of each class in some order, joined by `sep`.
        pending = [list(map(str, cls)) for cls in classes if cls]

        def go(text: str, k: int, left: list[str], first: bool) -> bool:
            if not left:
                if k + 1 == len(pending):
                    return text == ""
                return go(text, k + 1, list(pending[k + 1]), first)
            for i, piece in enumerate(left):
                head = piece if first else sep + piece
                if text.startswith(head) and go(
                    text[len(head) :], k, left[:i] + left[i + 1 :], False
                ):
                    return True
            return False

        return bool(pending) and go(got, 0, list(pending[0]), True)

    def cell_ok(got: object, c: tuple) -> bool:
        kind = c[0]
        if kind == "v":
            return same(got, c[1])
        if kind == "any":
            return any(same(got, v) for v in c[1])
        if kind == "concat":
            return concat_ok(got, c[1], c[2])
        return isinstance(got, list | tuple) and seq_ok(list(got), c[1])

    def row_ok(got: Sequence[object], want: Sequence[tuple]) -> bool:
        return len(got) == len(want) and all(cell_ok(g, w) for g, w in zip(got, want, strict=True))

    if len(rows) != len(choices):
        return False
    # A bipartite matching of rows to choice rows (Kuhn's augmenting paths),
    # over the choice rows that agree on the fixed columns where `==` decides.
    cands = _candidates(rows, choices) if same is _equal else None
    every = range(len(choices))
    edges = [
        [j for j in (cands[i] if cands is not None else every) if row_ok(got, choices[j])]
        for i, got in enumerate(rows)
    ]
    owner: list[int | None] = [None] * len(choices)

    def augment(i: int, seen: set[int]) -> bool:
        for j in edges[i]:
            if j in seen:
                continue
            seen.add(j)
            o = owner[j]
            if o is None or augment(o, seen):
                owner[j] = i
                return True
        return False

    return all(augment(i, set()) for i in range(len(rows)))


_TOKEN = re.compile(r'\s*(NULL|true|false|"(?:[^"\\]|\\.)*"|\[|\]|,|[^,\[\]]+)')
_ESCAPE = re.compile(r"\\(x[0-9a-fA-F]{2}|u\{[0-9a-fA-F]+\}|.)")


def _unquote(s: str) -> str:
    """A string in Lean's quotes (`String.quote`, which escapes with `\\x..`)."""

    def char(m: re.Match[str]) -> str:
        e = m.group(1)
        if e[0] == "x":
            return chr(int(e[1:], 16))
        if e[0] == "u":
            return chr(int(e[2:-1], 16))
        return {"n": "\n", "t": "\t", "r": "\r"}.get(e, e)

    return _ESCAPE.sub(char, s[1:-1])


def _value(x: str, doubles: bool) -> object:
    if x == "NULL":
        return None
    if x in ("true", "false"):
        return x == "true"
    if x.startswith('"'):
        return _unquote(x)
    if re.fullmatch(r"-?\d+", x):
        return int(x)
    # A decimal, as `Main.decimalString` prints it.
    if re.fullmatch(r"-?\d+\.\d+", x):
        return Decimal(x)
    if doubles and x.endswith("d"):
        return float(x[:-1])
    raise ValueError(f"cannot read {x!r} (a double?) from Lean's output")


def _parse_row(text: str, doubles: bool = False) -> tuple:
    """One row as `Row.render` prints it: `(v, …)`, lists as `[v, …]`."""
    tokens = [m.group(1) for m in _TOKEN.finditer(text.strip()[1:-1])]
    pos = 0

    def items(close: str | None) -> list[object]:
        nonlocal pos
        out: list[object] = []
        while pos < len(tokens) and tokens[pos] != close:
            t = tokens[pos]
            pos += 1
            if t == ",":
                continue
            if t == "[":
                out.append(items("]"))
                pos += 1  # the "]"
            else:
                out.append(_value(t.strip(), doubles))
        return out

    return tuple(items(None))


_ROWS_HEADER = re.compile(r"rows \((\d+)\):")


def parse_rows(output: str, doubles: bool = False) -> list[tuple]:
    """The rows section of `substrait-check` output (`renderCell` in `Main.lean`)."""
    # Lines end at `\n` only: a string may hold U+0085 or U+2028, which
    # `str.splitlines` also breaks at. The section is the last line `rows (N):`
    # and the N lines after it: a cell holding `rows (` sits on a row's line,
    # indented, and a plan's text before the section can hold it too (#4354, T30).
    lines = output.split("\n")
    heads = [i for i, line in enumerate(lines) if _ROWS_HEADER.fullmatch(line)]
    if not heads:
        raise ValueError(f"the checker's output has no rows section: {output[:200]!r}")
    at = heads[-1]
    n = int(_ROWS_HEADER.fullmatch(lines[at])[1])  # type: ignore[index]
    return [_parse_row(line, doubles) for line in lines[at + 1 : at + 1 + n]]
