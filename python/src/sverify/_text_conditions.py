"""The conditions of a text column (`TextFact`): how a report states one, and how a stated
one is read back. The checker takes the fact by name and reads no condition.

Internal: not part of sverify's public API.
"""

from __future__ import annotations

import functools
import itertools
import keyword
from typing import TYPE_CHECKING, Any, cast, get_args

import ibis.expr.operations as ops
import ibis.expr.types as ir

from sverify._scan import quote
from sverify.conditions import (
    Inferred,
    TableCondition,
    TextFact,
    outside,
    resolve,
)

if TYPE_CHECKING:
    from sverify.report import Condition


def names(col: str) -> tuple[str, str]:
    """How a condition names `col`: as an Ibis deferred (`_.col`, or
    `_["col"]` where it is no identifier) and as a quoted SQL identifier."""
    ref = f"_.{col}" if col.isidentifier() and not keyword.iskeyword(col) else f"_[{col!r}]"
    return ref, quote(col)


def null_passes(col: str, cond: Inferred) -> Inferred:
    """`cond` with its Ibis text letting NULL pass where its SQL does
    (`_.col.isnull() | ...`), so pasting the one reads as the other (#4475)."""
    ref, sql = names(col)
    if cond.startswith(f"{sql} IS NULL OR "):
        cond.text = f"{ref}.isnull() | {cond.text}"
    return cond


def squeeze(code: str) -> str:
    """Code without the spaces between tokens or one pair of outer
    parentheses. A string literal keeps its spaces: in a regular expression
    they are characters."""
    out: list[str] = []
    quote = ""
    escaped = False
    for ch in code:
        if quote:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = ""
        elif ch in "'\"":
            quote = ch
            out.append(ch)
        elif not ch.isspace():
            out.append(ch)
    code = "".join(out)
    return code[1:-1] if code.startswith("(") and code.endswith(")") else code


def text_condition(col: str, fact: TextFact, nulls: bool = True) -> Inferred:
    """`col` holds text of the declared `fact`; NULL passes with `nulls`. `"ascii"` is the
    precondition under which `ILIKE`, `reverse`, `ascii` and `levenshtein` agree across
    engines (#1506); `"plain"` that of a regular expression with `\\w`, `\\d`, `\\s` or
    `\\b`, no vertical tab either (`Text.classesDiffer`); `"upper_agreed"` and
    `"lower_agreed"` the agreed alphabet of `UPPER` or `LOWER`: no scalar the engines map
    differently (`Text.upperRaises`, `lowerRaises`, D51).
    Its SQL is DuckDB's, as every SQL condition's, and the same predicate as the writers'
    guard (`ascii_text`, `case_differs`), written here since `verify` needs no engine
    (#3396). Its Ibis form is one regular expression with the same characters."""
    ref, sql = names(col)
    bad = outside(fact)
    if fact in ("upper_agreed", "lower_agreed"):
        cond = f"NOT regexp_matches({sql}, '{bad}')"
    else:
        cond = f"(strlen({sql}) = length({sql}))"
        if fact == "plain":
            cond = f"({cond} AND NOT ({sql} LIKE '%\x0b%'))"
    if nulls:
        cond = f"{sql} IS NULL OR {cond}"
    out = null_passes(col, Inferred(cond, f"(~{ref}.re_search({bad!r}))"))
    out.column, out.fact = col, fact
    return out


@functools.lru_cache(maxsize=1024)
def reads_as_column(name: str) -> bool:
    """Whether SQL reads `name`, written without quotes, as the column of that name: `null` and
    `current_date` are values and `upper(s)` is a call. A condition is planned as SQL reads
    it, so a fact told of another reading would hold of nothing the condition checks."""
    import sqlglot
    from sqlglot import exp

    from sverify._plugins import SQL_DIALECT

    try:
        read = sqlglot.parse_one(name, read=SQL_DIALECT)
    except sqlglot.errors.SqlglotError:
        return False
    return type(read) is exp.Column and read.name == name and len(read.parts) == 1


def declared_text(cond: Condition, table: ir.Table) -> Inferred | None:
    """The text condition that a stated `cond` on `table` is; None where it is no such
    condition. An Ibis one is told by its expression, on whichever table it was written
    (`_.s`, `t.s`, a lambda); a SQL one by the SQL that a report prints, its column quoted
    or not. Either may leave out that NULL passes: it then rejects more rows."""
    if isinstance(cond, Inferred):
        return cond if cond.fact and cond.column in table.columns else None
    if isinstance(cond, TableCondition):
        return None
    ways = itertools.product(get_args(TextFact), (True, False))
    if isinstance(cond, str):
        stated = squeeze(cond)
        if not any(f in stated for f in ("strlen", "regexp_matches")):
            return None
        named = [c for c in table.columns if names(c)[1][1:-1] in cond]
        for col, (fact, nulls) in itertools.product(named, ways):
            c = text_condition(col, fact, nulls)
            bare = c.replace(names(col)[1], col) if reads_as_column(col) else c
            if table[col].type().is_string() and stated in (squeeze(c), squeeze(bare)):
                return c
        return None
    try:
        op = resolve(cond, table).op()
    except Exception:
        return None  # `condition_plan` says what is wrong with it
    fields = {s.arg for s in cast("list[ops.RegexSearch]", op.find(ops.RegexSearch))}
    if len(fields) != 1 or not isinstance(field := fields.pop(), ops.Field):
        return None
    if not isinstance(field.rel, ops.PhysicalTable) or field.name not in table.columns:
        return None
    text: Any = field.to_expr()
    for fact, nulls in ways:
        holds = ~text.re_search(outside(fact))
        forms = (text.isnull() | holds, holds | text.isnull()) if nulls else (holds,)
        if any(op == f.op() for f in forms):
            return text_condition(field.name, fact, nulls)
    return None
