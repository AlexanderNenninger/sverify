"""dbt tests and constraints as sverify conditions.

A generic test passes when its query finds no failing rows. Its condition is
the one a row passes by: `not_null(c)` is `c IS NOT NULL`. dbt's tests let
NULLs pass (`accepted_values`, `accepted_range` and the dbt-expectations
ranges and sets select the rows where the comparison is FALSE), so each
condition says `c IS NULL OR …`.

`unique(c)` differs: dbt ignores NULLs, so two NULLs pass, and `sv.unique`
counts NULLs as one key. A proof of `sv.unique(c)` implies dbt's test, so in
`ensures` it maps as it is; in `requires` only where `c` is also not NULL.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import sqlglot as sg
import sverify as sv
from sqlglot.parser import IsPredicatePrecedence
from sqlglot.tokens import TokenType

from sverify_dbt.adapters import CONDITIONS
from sverify_dbt.manifest import Test, _norm, _unquoted
from sverify_dbt.mapping_tables import ARGUMENTS, TABLE_LEVEL, _as_list, table_level

Condition = Any
"""A condition `sv.verify` takes: a SQL string, `sv.unique(...)` or
`sv.references(...)`."""


#: The exit of a test or constraint sverify-dbt does not map: dbt still runs
#: it, and the mapped form sverify proves.
_RUNS = "dbt still runs it; write it as dbt_utils.expression_is_true to have sverify prove it"
#: Why a foreign key of an input has no condition: its parent is none of the
#: relations the model reads.
NOT_READ = "the model does not read the referenced relation"
#: A relationships test or foreign key on a model's result.
_NO_FOREIGN_KEYS = (
    "sverify proves no foreign keys of a model's result; dbt still runs it, and the same "
    "test on a model that reads this one is a precondition sverify checks"
)


@dataclass
class Mapped:
    """A test or constraint as conditions, or why it has none."""

    conditions: list[Condition]
    reason: str | None = None
    """Why there is no condition (`conditions` is empty)."""
    columns: tuple[str, ...] = ()
    """The columns the conditions read."""
    schema: Callable[[list[str]], str | None] | None = None
    """A test of the model's column names alone, in the order of its result:
    None when it holds, else why not. It needs no proof, so `conditions`
    stays empty."""
    kind: str | None = None
    """The code of its kind in `sverify.DATASET_KINDS`, for a test on the
    model as a whole that sverify refuses."""


def ident(name: str) -> str:
    """`name` as a DuckDB identifier, quoted only where it has to be."""
    if re.fullmatch(r"[a-z_][a-z0-9_]*", name) and name not in _RESERVED:
        return name
    return '"' + name.replace('"', '""') + '"'


_RESERVED = {
    "select",
    "from",
    "where",
    "group",
    "order",
    "by",
    "limit",
    "union",
    "all",
    "and",
    "or",
    "not",
    "null",
    "is",
    "in",
    "as",
    "on",
    "join",
    "case",
    "when",
    "then",
    "else",
    "end",
    "true",
    "false",
    "between",
    "like",
    "distinct",
    "having",
    "with",
    "default",
    "check",
    "primary",
    "unique",
    "references",
    "table",
    "column",
    "user",
    "to",
}


def literal(v: Any, quote: bool = True, dialect: str = CONDITIONS) -> str:
    """A value of `accepted_values` as SQL: quoted strings unless `quote`
    is false, as dbt writes them.

    dbt writes `'{{ value }}'` as it is, escaping nothing, so a value with a
    quote is another string, or no SQL, in dbt's query, and in a dialect with
    backslash escapes (Spark's) so is one with a backslash.

    Raises:
        ValueError: The value is a string dbt's query reads as something else.
    """
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, int | float):
        return repr(v)
    s = str(v)
    if not quote:
        return _fragment(s, dialect)
    if "'" in s or ("\\" in s and dialect != CONDITIONS):
        raise ValueError(
            f"the value {s!r} has a quote or a backslash, which dbt writes into its query unescaped"
        )
    return "'" + s + "'"


#: The SQL of a test's arguments in another adapter's dialect that sverify-dbt
#: passes on as a condition: the nodes that read alike there and in the
#: conditions' dialect, DuckDB's, which `sv.verify` reads.
_PORTABLE = (
    sg.exp.Column,
    sg.exp.Identifier,
    sg.exp.Literal,
    sg.exp.Boolean,
    sg.exp.Null,
    sg.exp.Paren,
    sg.exp.Tuple,
    sg.exp.And,
    sg.exp.Or,
    sg.exp.Not,
    sg.exp.EQ,
    sg.exp.NEQ,
    sg.exp.GT,
    sg.exp.GTE,
    sg.exp.LT,
    sg.exp.LTE,
    sg.exp.Is,
    sg.exp.In,
    sg.exp.Between,
    sg.exp.Add,
    sg.exp.Sub,
    sg.exp.Mul,
    sg.exp.Neg,
    sg.exp.Coalesce,
)


def _fragment(sql: Any, dialect: str) -> Any:
    """`sql`, a test's argument written in `dialect`, as condition SQL. In
    DuckDB's it stays as written; in another it is read in its own dialect and
    kept only within `_PORTABLE`, so it means there what it means in DuckDB.

    Raises:
        ValueError: It does not parse, or it reads something outside that set.
    """
    if not isinstance(sql, str):
        return sql
    if dialect == CONDITIONS:
        _check_parentheses(sql)
        return sql
    try:
        tree = sg.parse_one(sql, read=dialect)
    except sg.errors.SqlglotError as e:
        raise ValueError(f"{sql!r} does not parse as {dialect} SQL") from e
    _check_precedence(sql, tree, dialect)
    tokens = sg.tokenize(sql, read=dialect)
    for t in tokens:
        text = sql[t.start : t.end + 1]
        if t.token_type == TokenType.STRING and "\\" in text and _unescaped(text) != t.text:
            raise ValueError(
                f"the string {text}: sverify-dbt doesn't read one of its escapes in {dialect} "
                "SQL; write the character itself"
            )
    # SQLGlot drops a unary `+`, which casts a string in Spark (SG-12, #5295).
    plus = sum(t.token_type == TokenType.PLUS for t in tokens)
    if plus != len(list(tree.find_all(sg.exp.Add))):
        raise ValueError(f"a unary + in {sql!r}: sverify-dbt does not read it in {dialect} SQL")
    other = next((n for n in tree.walk() if not isinstance(n, _PORTABLE)), None)
    if other is not None:
        raise ValueError(
            f"{other.sql(dialect)} in {sql!r}: sverify-dbt reads a {dialect} test's SQL within "
            "columns, literals, comparisons, AND, OR, NOT, IS, IN, BETWEEN, +, -, * and coalesce"
        )
    return tree.sql(CONDITIONS)


def _check_parentheses(sql: str) -> None:
    """Refuse text that closes a parenthesis it didn't open, or leaves one open. dbt writes
    `a) or (b` into `not(…)` as `not(a) or (b)`, and sverify-dbt would prove `(a) or (b)`."""
    depth = 0
    try:
        for t in sg.tokenize(sql, read=CONDITIONS):
            depth += (t.token_type == TokenType.L_PAREN) - (t.token_type == TokenType.R_PAREN)
            if depth < 0:
                break
    except sg.errors.SqlglotError as e:
        raise ValueError(f"{sql!r} does not parse as {CONDITIONS} SQL") from e
    if depth:
        raise ValueError(f"the parentheses of {sql!r} do not match")


#: The escapes that Snowflake documents and that give the same character in Spark: the
#: simple ones, and `\u` with four digits, but for a NUL and half of a surrogate pair.
#: SQLGlot reads others too, `\1` say, by rules of its own (#6936).
_ESCAPES = {"b": "\b", "n": "\n", "r": "\r", "t": "\t", "\\": "\\", "'": "'", '"': '"'}
_ESCAPE = re.compile(r"""\\(?:([bnrt\\'"])|u(?!0000|[dD][89a-fA-F])([0-9a-fA-F]{4}))|(\\)|''""")


def _unescaped(text: str) -> str | None:
    """The value of the string written `text`, with its quotes, or None for one with a
    backslash that isn't an escape of `_ESCAPE`."""
    if any(m[3] for m in _ESCAPE.finditer(text[1:-1])):
        return None
    return _ESCAPE.sub(
        lambda m: _ESCAPES[m[1]] if m[1] else chr(int(m[2], 16)) if m[2] else "'", text[1:-1]
    )


#: The operators whose precedence beside one another differs between engines, or isn't
#: documented: comparisons, `IN` and `BETWEEN`.
_COMPARED = (
    sg.exp.EQ,
    sg.exp.NEQ,
    sg.exp.GT,
    sg.exp.GTE,
    sg.exp.LT,
    sg.exp.LTE,
    sg.exp.In,
    sg.exp.Between,
)


def _check_precedence(sql: str, tree: Any, dialect: str) -> None:
    """Refuse a comparison, `IN`, `BETWEEN` or `IS` beside another one where only
    parentheses say which comes first: SQLGlot picks a reading that the engine may not
    have, and a test would be proved under it (#6920). Spark reads `a = b IN (x)` as
    `(a = b) IN (x)`, SQLGlot as `a = (b IN (x))`. Where SQLGlot binds `IS` tighter than a
    comparison, as for Snowflake, it writes the parentheses of `a = (b IS NULL)` into the
    tree itself, so the text is also read with the other precedence, and compared. An `IS`
    after a `BETWEEN` may take the upper bound alone, `n BETWEEN 1 AND (m IS NULL)`."""
    base: Any = sg.Dialect.get_or_raise(dialect)
    low = _loose_parser(base).parse(base.tokenize(sql), sql)[0]
    if (
        _unparenthesized(tree) == _unparenthesized(low)
        and not any(
            isinstance(inner.this if isinstance(inner, sg.exp.Not) else inner, _COMPARED)
            for outer in tree.find_all(*_COMPARED)
            for inner in (outer.this, outer.args.get("expression"))
        )
        and not any(_open_between(n.this) for n in low.find_all(sg.exp.Is))
    ):
        return
    raise ValueError(
        f"comparisons beside each other without parentheses in {sql!r}: write the ones you "
        "mean, such as (a = b) IS NULL or a = (b IS NULL)"
    )


def _loose_parser(base: Any) -> Any:
    """SQLGlot's parser for the dialect `base`, with `IS` binding looser than a comparison.
    It marks the parentheses that the text has, since the parser adds some of its own,
    around `n NOT BETWEEN 1 AND 2` before an `IS`."""
    parser: Any = type(base.parser())

    def paren(self: Any) -> Any:
        node = parser._parse_paren(self)
        if isinstance(node, sg.exp.Paren):
            node.meta["written"] = True
        return node

    names = {"IS_PREDICATE_PRECEDENCE": IsPredicatePrecedence.LOW, "_parse_paren": paren}
    return type("Loose", (parser,), names)(dialect=base)


def _open_between(node: Any) -> bool:
    """Whether `node`, left of an `IS`, is a `BETWEEN` without parentheses of the text's."""
    while isinstance(node, sg.exp.Not) or (
        isinstance(node, sg.exp.Paren) and "written" not in node.meta
    ):
        node = node.this
    return isinstance(node, sg.exp.Between)


def _unparenthesized(tree: Any) -> Any:
    """`tree` with what its parentheses hold in their place."""
    root = sg.exp.Paren(this=tree.copy())
    for paren in list(root.this.find_all(sg.exp.Paren)):
        paren.replace(paren.this)
    return root.this


def _column_expression(col: str, rest: Any, is_expression: bool, dialect: str) -> Any:
    """`rest`, the text after a column in a test's query (`> 0`), with `col`
    in front of it as condition SQL. A column name is quoted as DuckDB reads
    it, after the text is read in `dialect` with a plain name in its place."""
    if not isinstance(rest, str):
        return rest
    if is_expression:
        return _fragment(f"{col} {rest}", dialect)
    return _beside(ident(col), rest, dialect)


def _beside(left: str, rest: str, dialect: str) -> str:
    """`rest`, the text that dbt writes after `left` (`>= m`), read in `dialect` with a
    plain name in place of `left`, which is condition SQL already. The two are read
    together, since `m is null` is clear alone and `n >= m is null` isn't (#6928)."""
    if dialect == CONDITIONS:
        return f"{left} {_fragment(rest, dialect)}"
    if _PLACEHOLDER in rest:
        raise ValueError(f"{rest!r} names {_PLACEHOLDER}")
    try:
        return _fragment(f"{_PLACEHOLDER} {rest}", dialect).replace(_PLACEHOLDER, left)
    except ValueError as e:
        raise ValueError(str(e).replace(_PLACEHOLDER, left)) from None


_PLACEHOLDER = "sverify_column"


def _null_passes(col: str, cond: str) -> str:
    return f"{ident(col)} IS NULL OR ({cond})"


def _filtered(cond: str, where: str | None) -> str:
    """`cond` on the rows `where` keeps, as dbt's `where` config and
    dbt-expectations' `row_condition` filter the rows a test sees."""
    return f"NOT coalesce(({where}), FALSE) OR ({cond})" if where else cond


def _is_literal(v: Any, dialect: str) -> bool:
    """`v`, a bound in `dialect`, is a number or a quoted string, which no row can make NULL."""
    if isinstance(v, int | float):
        return True
    try:
        tree = sg.parse_one(str(v), read=dialect)
    except sg.errors.SqlglotError:
        return False
    return isinstance(tree.this if isinstance(tree, sg.exp.Neg) else tree, sg.exp.Literal)


def _check_bound(bound: Any, dialect: str) -> None:
    """Refuse a bound of `accepted_range` that is an `AND`, `OR` or `NOT`. dbt writes
    `not c >= {bound}`, whose `not` ends before an `or` of the bound's own (#6974)."""
    try:
        tree = sg.parse_one(str(bound), read=dialect)
    except sg.errors.SqlglotError as e:
        raise ValueError(f"the bound {bound!r} does not parse as {dialect} SQL") from e
    if isinstance(tree, sg.exp.Connector | sg.exp.Not):
        raise ValueError(
            f"the bound {bound!r} has an AND, OR or NOT outside parentheses, and dbt's query "
            "negates only a part of it: put the bound in parentheses"
        )


def _range(
    col: str,
    lo: Any,
    hi: Any,
    strict: bool,
    dialect: str,
    *,
    together: bool = False,
    left: str | None = None,
) -> str | None:
    """`col`, or `left`, an expression that is NULL where `col` is, within the bounds, SQL in
    `dialect`, as dbt's range tests pass it. They keep the
    rows where no comparison is FALSE, so a NULL bound (a column of the row,
    say) passes: each comparison reads `coalesce(…, TRUE)`, unless the bound
    is a literal and only `col IS NULL` makes it UNKNOWN. With `together`,
    dbt-expectations' range: one AND of the comparisons is tested, so a NULL
    bound lets the row pass only when the other comparison is not FALSE."""
    left = left or ident(col)
    parts = []
    for op, bound in ((">", lo), ("<", hi)):
        if bound is not None:
            if not together:
                _check_bound(bound, dialect)
            parts.append(_beside(left, f"{op if strict else op + '='} {bound}", dialect))
    if not parts:
        return None
    if all(_is_literal(b, dialect) for b in (lo, hi) if b is not None):
        return _null_passes(col, " AND ".join(parts))
    if together:
        return f"coalesce(({' AND '.join(parts)}), TRUE)"
    return " AND ".join(f"coalesce(({p}), TRUE)" for p in parts)


def test_conditions(
    test: Test,
    *,
    side: str,
    table_of: Callable[[str], str | None],
    not_null: set[str] = frozenset(),  # type: ignore[assignment]
    siblings: Sequence[Test] = (),
) -> Mapped:
    """The conditions a test states about the relation it is on.

    Args:
        test: The test.
        side: `"requires"` (the relation is an input) or `"ensures"` (the
            relation is the model being checked).
        table_of: The input table name of a relation, by unique id, or None
            when the model does not read it (for `relationships`).
        not_null: The columns known not NULL, for `unique` in `requires`.
        siblings: The other tests that hold on the relation, for
            `mutually_exclusive_ranges` in `requires`.

    A test written in a way sverify rejects (a `field` that is no column
    name, say) has no condition and says why: one test never stops the run
    (#3181).
    """
    if jinja := _jinja_argument(test):
        return Mapped(
            [],
            f"its argument {jinja} is Jinja, which dbt renders only when it runs the test; "
            "dbt still runs it",
        )
    test, other = _as_run(test)
    try:
        got = _test_conditions(test, side, table_of, not_null, siblings)
    except (ValueError, TypeError) as e:
        return Mapped([], f"sverify cannot read it: {e}; dbt still runs it")
    if (got.conditions or got.schema) and other:
        return Mapped([], f"dbt runs {other} for it, not a test sverify-dbt reads; {_RUNS}")
    if (got.conditions or got.schema) and (unread := _unread_argument(test)):
        return Mapped([], f"{unread}; dbt still runs it")
    if side == "ensures" and (got.conditions or got.schema) and not test.strict:
        # A test with thresholds holds when no row fails it, so its strict
        # conditions prove it, if dbt passes it then. dbt compares
        # `fail_calc` over the failing rows with each threshold
        # (`default__get_test_sql`, dbt-adapters 1.24.5): `count(*)` of no
        # rows is 0, whatever the size of the model, an empty one included.
        # Any other aggregate of no rows is NULL, which dbt reports as an
        # error, not a pass, and a column of `count` may not be one of the
        # failing rows'. It is assumed downstream only once proved
        # (`_Checker._holds`).
        if _norm(test.fail_calc) not in ("count(*)", "count(1)"):
            return Mapped(
                [],
                f"fail_calc {test.fail_calc!r}: sverify reads count(*) and count(1), whose value "
                "over no failing rows it knows; dbt still runs it",
            )
        try:
            # A test of column names has no condition: its failing rows are none
            # when the names match.
            for c in got.conditions or ["TRUE"]:
                sv.threshold(c, fails=test.fails_if, none_failing=0, empty=0)
        except ValueError as e:
            return Mapped([], f"{str(e).removeprefix('threshold: ')}; dbt still runs it")
    return got


#: The packages whose generic tests sverify-dbt maps, besides dbt's own.
_PACKAGES = frozenset({"dbt_utils", "dbt_expectations", "dbt_constraints"})


def _as_run(test: Test) -> tuple[Test, str | None]:
    """`test` with the kind of the macro dbt runs for it, and None; or `test`
    and that macro, where it is no test of dbt's or of `_PACKAGES`: a
    package's or project's own `not_null` checks what it likes (#3700). dbt
    may run another package's test of the same name (dbt_expectations'
    `expression_is_true` for `dbt_utils.expression_is_true`), which is read
    as that package's. A test built by hand (`Test.macro` None) runs its
    kind's."""
    if test.kind is None:  # a singular test
        return test, None
    ns, _, base = test.kind.rpartition(".")
    if test.macro is None:
        pkg = ns or "dbt"
    else:
        m = re.fullmatch(rf"macro\.(\w+)\.test_{re.escape(base)}", test.macro)
        pkg = m.group(1) if m else ""
    if pkg != "dbt" and pkg not in _PACKAGES:
        return test, test.macro or f"a test macro the manifest does not name ({test.kind})"
    kind = base if pkg == "dbt" else f"{pkg}.{base}"
    return (test if kind == test.kind else dataclasses.replace(test, kind=kind)), None


#: What dbt renders in a test's arguments besides Jinja's delimiters: a string
#: that is one bare call of these functions (`values: ['var("ok")']`), and a
#: comment (`add_rendered_test_kwargs`, dbt-core 1.12, #4525).
_BARE_CALL = re.compile(r"\s*(env_var|ref|var|source|doc)\s*\(.+\)\s*")


def _is_jinja(name: str, x: Any) -> bool:
    """`x`, the value of argument `name`, is rendered by dbt. The arguments
    that name a model (`to`, `pk_table_name`) are bare `ref(...)`s that a
    mapping reads through the test's dependencies, not their text."""
    return isinstance(x, str) and (
        "{{" in x
        or "{%" in x
        or "{#" in x
        or (name not in ("to", "pk_table_name") and _BARE_CALL.fullmatch(x) is not None)
    )


def _jinja_argument(test: Test) -> str | None:
    """The first argument of `test` written as Jinja: dbt keeps it unrendered
    in the manifest (`values: "{{ var('statuses') }}"`), so its text is not
    the value the test reads (#3699). `model` is always Jinja, and no
    mapping reads it."""
    for name, v in test.kwargs.items():
        if name != "model" and any(_is_jinja(name, x) for x in _as_list(v)):
            return f"{name} ({v!r})" if len(repr(v)) <= 40 else name
    return None


#: What dbt gives every generic test besides its own arguments, or takes into its config.
_GENERIC = frozenset(
    {
        *("model", "column_name", "name", "description", "config", "severity", "tags"),
        *("enabled", "where", "limit", "warn_if", "error_if", "fail_calc", "store_failures"),
        *("store_failures_as", "sql_header", "meta", "group", "database", "schema", "alias"),
    }
)


def _unread_argument(test: Test) -> str | None:
    """Why `test` may check something else than its mapping says: it has an argument the mapping
    doesn't know (`ARGUMENTS`, #6554), or a column that dbt puts in quotes twice (#6541)."""
    known = ARGUMENTS.get(test.kind or "", frozenset()) | _GENERIC
    if unknown := sorted(test.kwargs.keys() - known):
        return f"sverify-dbt does not read its argument {unknown[0]}"
    if test.kwargs.get("quote_columns"):
        for k in sorted(_QUOTED_COLUMNS & test.kwargs.keys()):
            for name in _as_list(test.kwargs[k]):
                if isinstance(name, str) and ('"' in name or "`" in name):
                    return (
                        f"with quote_columns dbt puts the name {name} in quotes once more, which "
                        "names another column or none: write it without quotes"
                    )
    return None


def _in_values(
    col: str, kw: dict[str, Any], negate: bool, dialect: str, nulls_pass: bool = True
) -> str | Mapped | None:
    """`col` is (`negate`: is not) one of the values of an `accepted_values`
    test (`values`, or dbt-expectations' `value_set`); None with no values.
    A list that is no list is refused: dbt iterates a string character by
    character (#3699). With `nulls_pass` a NULL `col` passes, as in dbt's
    `accepted_values`; dbt-expectations' `expect_column_values_to_be_in_set`
    joins the column to the set, so a NULL fails it (#4523).

    A NULL in an unquoted list (`quote: false`, value `NULL`) matches nothing.
    `accepted_values` then never finds a row outside the list, since `x NOT
    IN (…, NULL)` is not TRUE (#4524); a join and `not_accepted_values` just
    drop it."""
    values = kw.get("values", kw.get("value_set"))
    if values is None:
        return None
    if not isinstance(values, list | tuple):
        return Mapped([], "its values are no list")
    quote = kw.get("quote", kw.get("quote_values", True))
    items = [literal(v, quote, dialect) for v in values]
    plain = [i for i in items if i.strip().upper() != "NULL"]
    # With `accepted_values`, a NULL in the list is what lets every row pass.
    keep = len(plain) < len(items) and not negate and nulls_pass
    if not keep:
        items = plain
    if not items:
        return None
    op = "NOT IN" if negate else "IN"
    cond = f"{ident(col)} {op} ({', '.join(items)})"
    if keep:
        return f"coalesce(({cond}), TRUE)"
    return _null_passes(col, cond) if nulls_pass else cond


def _test_conditions(
    test: Test,
    side: str,
    table_of: Callable[[str], str | None],
    not_null: set[str],
    siblings: Sequence[Test],
) -> Mapped:
    k, col = test.kind, test.column
    if k is None:
        return Mapped([], "a singular test: sverify-dbt reads generic tests only")
    base = k.split(".")[-1]
    ns = k.split(".")[0] if "." in k else None
    if test.column_is_expression and base != "expression_is_true":
        return Mapped([], f"its column_name {col!r} is no column name; dbt still runs it")
    # The arguments that are SQL, as condition SQL. A column test's `expression` and its
    # bounds are the rest of a comparison: they are read with the column in front of them.
    beside = {"expression", "min_value", "max_value"} if col else set()
    kw = {
        a: _fragment(v, test.dialect) if a in _SQL_ARGUMENTS - beside else v
        for a, v in test.kwargs.items()
    }
    row_filter = _fragment(test.where, test.dialect)
    if ns == "dbt_expectations" and kw.get("row_condition"):
        row_filter = (
            f"({row_filter}) AND ({kw['row_condition']})" if row_filter else kw["row_condition"]
        )
    if k == "dbt_utils.expression_is_true" and (only := kw.get("condition")) is not None:
        if not isinstance(only, str) or not only.strip():
            return Mapped([], "its condition is no SQL text; dbt still runs it")
        row_filter = f"({row_filter}) AND ({only})" if row_filter else only
    cond: str | None = None
    if base in ("not_null", "expect_column_values_to_not_be_null") and col:
        cond = f"{ident(col)} IS NOT NULL"
    elif base == "expect_column_values_to_be_null" and col:
        cond = f"{ident(col)} IS NULL"
    elif base in ("unique", "expect_column_values_to_be_unique") and col:
        return _unique(test, (col,), side, not_null, row_filter, nulls_ignored=True)
    elif base in ("unique_combination_of_columns", "expect_compound_columns_to_be_unique"):
        cols = test.columns
        if cols is None:
            return Mapped([], "the test names no columns")
        if not cols:
            return Mapped([], "its columns are no list of column names")
        ignore = str(kw.get("ignore_row_if", "all_values_are_missing"))
        nulls_ignored = ns == "dbt_expectations" and ignore != "never"
        return _unique(test, tuple(cols), side, not_null, row_filter, nulls_ignored)
    elif base in ("accepted_values", "expect_column_values_to_be_in_set") and col:
        made = _in_values(col, kw, False, test.dialect, nulls_pass=base == "accepted_values")
        if isinstance(made, Mapped):
            return made
        cond = made
    elif base == "accepted_range" and ns == "dbt_utils" and col:
        strict = not kw.get("inclusive", True)
        cond = _range(col, kw.get("min_value"), kw.get("max_value"), strict, test.dialect)
    elif base == "expect_column_values_to_be_between" and col:
        strict = bool(kw.get("strictly", False))
        lo, hi = kw.get("min_value"), kw.get("max_value")
        cond = _range(col, lo, hi, strict, test.dialect, together=True)
    elif base == "expression_is_true":
        if ns == "dbt_expectations" and (
            _norm(str(kw.get("test_condition", "= true"))) != "=true" or kw.get("group_by_columns")
        ):
            return Mapped([], "a test_condition or group_by_columns has no sverify condition")
        expr = kw.get("expression")
        if not expr:
            return Mapped([], "the test has no expression")
        if col:
            expr = _column_expression(col, expr, test.column_is_expression, test.dialect)
        cond = f"coalesce(({expr}), TRUE)"
    elif base == "relationships" and col:
        return _references(test, (col,), (kw.get("field"),), side, table_of)
    elif ns == "dbt_constraints" and base in ("primary_key", "unique_key"):
        return _constraint_key(test, base, side, not_null, row_filter)
    elif ns == "dbt_constraints" and base == "foreign_key":
        fk = _as_list(kw.get("fk_column_names")) or [kw.get("fk_column_name") or col]
        pk = _as_list(kw.get("pk_column_names")) or [kw.get("pk_column_name") or kw.get("field")]
        return _references(test, tuple(fk), tuple(pk), side, table_of)
    elif base == "mutually_exclusive_ranges" and ns == "dbt_utils":
        return _ranges(test, side, siblings)
    elif base in TABLE_LEVEL:
        return table_level(test, base, side, row_filter)
    elif (made := _row_test(base, col, kw, test.dialect)) is not None:
        if isinstance(made, Mapped):
            return made
        cond = made
    else:
        return Mapped([], f"sverify-dbt has no mapping for {k}; {_RUNS}")
    if cond is None:
        return Mapped([], f"the {k} test has no bounds or values")
    return Mapped([_filtered(cond, row_filter)], columns=_cols(test))


#: The arguments of a generic test that are SQL in the adapter's dialect.
_SQL_ARGUMENTS = frozenset(
    {
        "expression",
        "condition",
        "row_condition",
        "min_value",
        "max_value",
        "lower_bound_column",
        "upper_bound_column",
    }
)


def not_null_columns(test: Test) -> set[str]:
    """The columns `test` keeps from being NULL on every row, as its
    conditions say (`not_null`, a primary key; none under a `where`)."""
    got = test_conditions(test, side="ensures", table_of=lambda _: None)
    return {c for c in got.columns if f"{ident(c)} IS NOT NULL" in got.conditions}


def _match(
    col: str, kind: str, patterns: list[str], flags: str, match_on: str, negate: bool, dialect: str
) -> Any:
    """`col` matches (`kind` regex or like) any or all of `patterns`, or none of them
    (`negate`), as dbt-expectations words each test."""
    if not patterns:
        return Mapped([], f"the test names no {kind} pattern")
    if kind == "regex":
        if dialect != CONDITIONS:
            return Mapped(
                [],
                f"sverify reads regular expressions as DuckDB's, not {dialect}'s; "
                "dbt still runs it",
            )
        if flags:
            return Mapped([], f"sverify reads no regex flags ({flags!r}); dbt still runs it")
        atoms = [f"regexp_matches({ident(col)}, {literal(p, dialect=dialect)})" for p in patterns]
    else:
        if dialect != CONDITIONS and any("\\" in p for p in patterns):
            # Spark's LIKE, for one, escapes with a backslash by default; DuckDB's has no escape.
            return Mapped([], f"a {dialect} LIKE pattern with a backslash; dbt still runs it")
        atoms = [f"{ident(col)} LIKE {literal(p, dialect=dialect)}" for p in patterns]
    if match_on not in ("any", "all"):
        return Mapped([], f"match_on: {match_on} is not any or all")
    if negate:
        # dbt-expectations joins the atoms `NOT a` with OR for "any" and AND for "all".
        join = " AND " if match_on == "any" else " OR "
        return _null_passes(col, f"NOT ({join.join(atoms)})")
    return _null_passes(col, f" {'AND' if match_on == 'all' else 'OR'} ".join(atoms))


def _row_test(base: str, col: str | None, kw: dict[str, Any], dialect: str) -> Any:
    """The row-level tests of dbt-utils and dbt-expectations on strings, lengths
    and pairs of columns: a condition, a `Mapped` refusal, or None when
    `base` is no such test. NULLs pass, as in dbt."""
    flags = str(kw.get("flags") or "")
    match_on = str(kw.get("match_on", "any"))
    if col:
        c = ident(col)
        regex: dict[str, tuple[str, bool, bool]] = {
            "expect_column_values_to_match_regex": ("regex", False, False),
            "expect_column_values_to_not_match_regex": ("regex", True, False),
            "expect_column_values_to_match_regex_list": ("regex", False, True),
            "expect_column_values_to_not_match_regex_list": ("regex", True, True),
            "expect_column_values_to_match_like_pattern": ("like", False, False),
            "expect_column_values_to_not_match_like_pattern": ("like", True, False),
            "expect_column_values_to_match_like_pattern_list": ("like", False, True),
            "expect_column_values_to_not_match_like_pattern_list": ("like", True, True),
        }
        if base in regex:
            kind, negate, many = regex[base]
            key = f"{'regex' if kind == 'regex' else 'like_pattern'}{'_list' if many else ''}"
            raw = kw.get(key)
            # dbt-expectations loops over a list, and writes a lone pattern into a
            # string: a string where it loops reads each character as a pattern.
            if raw is not None and many != isinstance(raw, list | tuple):
                return Mapped([], f"its {key} is {'no list' if many else 'a list'}")
            patterns = _as_list(raw)
            if not all(isinstance(p, str) for p in patterns):
                return Mapped([], f"its {key} holds no strings")
            return _match(col, kind, patterns, flags, match_on, negate, dialect)
        if base in ("not_accepted_values", "expect_column_values_to_not_be_in_set"):
            return _in_values(col, kw, True, dialect)
        if base == "not_empty_string":
            # The macro trims where `trim_whitespace == true`, which 1 meets and
            # the string "true" does not.
            trim = kw.get("trim_whitespace", True) == 1
            return _null_passes(col, f"{'trim(' + c + ')' if trim else c} <> ''")
        if base == "expect_column_value_lengths_to_equal":
            if "value" not in kw:
                return None
            value = kw["value"]
            cond = _beside(f"length({c})", f"= {value}", dialect)
            # dbt tests the whole comparison. It is NULL where `c` is, unless the value has an
            # operator of its own: `NULL = 0 AND FALSE` is FALSE, and the row fails (#6974).
            return (
                _null_passes(col, cond)
                if _is_literal(value, dialect)
                else f"coalesce(({cond}), TRUE)"
            )
        if base == "expect_column_value_lengths_to_be_between":
            lo, hi = kw.get("min_value"), kw.get("max_value")
            strict = bool(kw.get("strictly"))
            return _range(col, lo, hi, strict, dialect, together=True, left=f"length({c})")
    a, b = kw.get("column_A"), kw.get("column_B")
    if base == "expect_column_pair_values_A_to_be_greater_than_B" and a and b:
        return f"coalesce(({ident(a)} {'>=' if kw.get('or_equal') else '>'} {ident(b)}), TRUE)"
    if base == "expect_column_pair_values_to_be_equal" and a and b:
        return f"coalesce(({ident(a)} = {ident(b)}), TRUE)"
    return None


#: The arguments of a mapped test that name the model's columns or are SQL over them. The
#: others hold values, patterns or settings, or name another relation or its columns.
_OWN = _SQL_ARGUMENTS | {"column_name", "column_A", "column_B", "partition_by", "column_list"}
_OWN |= {"combination_of_columns", "column_names", "fk_column_names", "fk_column_name"}


#: The arguments that dbt_utils, dbt_expectations and dbt_constraints write in quotes
#: with `quote_columns: true`.
_QUOTED_COLUMNS = {"combination_of_columns", "column_list", "column_names", "column_name"}
_QUOTED_COLUMNS |= {"fk_column_names", "fk_column_name"}


def names_written(test: Test) -> set[tuple[str, bool]]:
    """The names in a test's SQL (its column, its arguments, its `where`), each with whether
    it is quoted: dbt writes them into the test's query as they are, and with
    `quote_columns: true` the columns in quotes (#6541).

    Raises:
        sg.errors.TokenError: One of them is no SQL, such as a name with one quote in it.
    """
    args = {"column_name": test.column, **test.kwargs}
    out: set[tuple[str, bool]] = set()
    if args.get("quote_columns"):
        for k in _QUOTED_COLUMNS & args.keys():
            out |= {(x, True) for x in _as_list(args.pop(k)) if isinstance(x, str)}
    own = _OWN
    if not args.get("quote", args.get("quote_values", True)):  # the values are SQL then
        own = own | {"values", "value_set"}
    texts = [test.where, *(x for k, v in args.items() if k in own for x in _as_list(v))]
    for text in texts:
        if isinstance(text, str):
            out |= {
                (t.text, t.token_type == TokenType.IDENTIFIER)
                for t in sg.tokenize(text, read=test.dialect)
                if t.token_type != TokenType.STRING
            }
    return out


def _cols(test: Test) -> tuple[str, ...]:
    if cols := test.columns:
        return cols
    pair = tuple(test.kwargs[k] for k in ("column_A", "column_B") if test.kwargs.get(k))
    if pair:
        return pair
    return (test.column,) if test.column and not test.column_is_expression else ()


def _unique(
    test: Test,
    cols: tuple[str, ...],
    side: str,
    not_null: set[str],
    where: str | None,
    nulls_ignored: bool,
) -> Mapped:
    if where:
        return Mapped([], "a uniqueness test with a where filter has no sverify condition")
    if side == "requires" and nulls_ignored and not all(c in not_null for c in cols):
        nullable = ", ".join(c for c in cols if c not in not_null)
        return Mapped(
            [],
            f"dbt's {test.kind} lets NULLs repeat, and sv.unique counts them as one key: "
            f"assumed only with a not_null test on {nullable}",
            cols,
        )
    return Mapped([sv.unique(*cols)], columns=cols)


def _constraint_key(
    test: Test, base: str, side: str, not_null: set[str], where: str | None
) -> Mapped:
    """dbt_constraints' `primary_key` and `unique_key`, as the package's test
    SQL reads them (`default__test_primary_key`, 1.0.10): a `GROUP BY` of the
    columns `HAVING count(*) > 1`, which counts NULLs as one key as
    `sv.unique` does, and for a primary key any NULL in them too."""
    cols = test.columns if test.columns is not None else ((test.column,) if test.column else None)
    if not cols:
        return Mapped([], "the test names no columns")
    got = _unique(test, cols, side, not_null, where, nulls_ignored=False)
    if base == "primary_key" and got.conditions:
        got.conditions = [*(f"{ident(c)} IS NOT NULL" for c in cols), *got.conditions]
    return got


def _references(
    test: Test,
    cols: tuple[Any, ...],
    fields: tuple[Any, ...],
    side: str,
    table_of: Callable[[str], str | None],
) -> Mapped:
    """`relationships` and dbt_constraints' `foreign_key`: each row whose
    `cols` are all non-NULL matches a row of the referenced relation on its
    `fields` (SQL's MATCH SIMPLE, as both tests' SQL reads it)."""
    if not all(isinstance(c, str) and c for c in cols):
        return Mapped([], "its columns are no list of column names; dbt still runs it")
    if side == "ensures":
        return Mapped([], _NO_FOREIGN_KEYS, cols)
    if test.where:
        return Mapped([], "a foreign key with a where filter has no sverify condition", cols)
    if test.parent is None:
        return Mapped(
            [],
            f"its parent {test.parent_argument!r} is not a ref or a source of the project; "
            "dbt still runs it",
            cols,
        )
    target = table_of(test.parent)
    if target is None or not all(fields):
        return Mapped([], NOT_READ, cols)
    if len(fields) != len(cols) or not all(isinstance(f, str) for f in fields):
        return Mapped([], "its field is not one column name per column; dbt still runs it", cols)
    fields = tuple(_unquoted(f) for f in fields)
    to = (target, fields[0] if len(fields) == 1 else list(fields))
    return Mapped([sv.references(*cols, to=to)], columns=cols)


def _ranges(test: Test, side: str, siblings: Sequence[Test]) -> Mapped:
    """`dbt_utils.mutually_exclusive_ranges` as `sv.non_overlapping`, read from
    dbt-utils 1.4.1's macro (`macros/generic_tests/mutually_exclusive_ranges.sql`).

    Per `partition_by`, ordered by the lower then the upper bound, the macro
    fails a row whose bounds are not `lower < upper` (`<=` with
    `zero_length_range_allowed`), a NULL bound included, and a row other than
    the last whose upper bound is not `<=` (`=`, `<` by `gaps`) the next lower
    bound. Every variant implies `non_overlapping(lower, upper, by=...)`.

    An open end written `coalesce(hi, L)` implies it only with `lo < L` on
    every row from another test: then the open row is the last of its
    partition. In `ensures` the test is stronger than the condition, so it maps
    plain columns with `gaps: allowed` only, adding what the macro demands of
    each row."""
    kw = test.kwargs
    if test.where:
        return Mapped([], "mutually_exclusive_ranges with a where filter has no sverify condition")
    lo, by = _column(kw.get("lower_bound_column")), _columns(kw.get("partition_by"))
    if lo is None or by is None:
        return Mapped([], "its bounds and partition_by are not plain columns; dbt still runs it")
    upper = _parse(kw.get("upper_bound_column"))
    hi, end = _column(upper), None
    if hi is None and isinstance(upper, sg.exp.Coalesce) and len(upper.expressions) == 1:
        hi, end = _column(upper.this), upper.expressions[0]
    if hi is None:
        return Mapped(
            [], "its upper bound is neither a column nor coalesce(column, value); dbt still runs it"
        )
    cond = sv.non_overlapping(lo, hi, by=by)
    cols = (*by, lo, hi)
    if side == "ensures":
        if end is not None or kw.get("gaps", "allowed") != "allowed":
            return Mapped([], "sverify proves it only on plain columns with gaps: allowed", cols)
        op = "<=" if kw.get("zero_length_range_allowed") else "<"
        return Mapped(
            [cond, f"{ident(hi)} IS NOT NULL", f"{ident(lo)} {op} {ident(hi)}"], columns=cols
        )
    if end is not None and not _constant(end):
        return Mapped(
            [],
            f"an open end written coalesce({hi}, {end.sql(CONDITIONS)}) is assumed only where "
            "the value is a constant: two open rows with different values may overlap",
            cols,
        )
    if end is not None:
        below = sg.exp.LT(this=sg.exp.column(lo), expression=end.copy()).sql(CONDITIONS)
        if not any(below in _row_conditions(t, lo) for t in siblings):
            return Mapped(
                [],
                f"an open end written coalesce({hi}, {end.sql(CONDITIONS)}) is assumed only with "
                f"a test that {below} on every row",
                cols,
            )
    return Mapped([cond], columns=cols)


#: What a constant is made of: literals, signs, arithmetic and casts of them.
_CONSTANT = (
    sg.exp.Literal,
    sg.exp.Neg,
    sg.exp.Paren,
    sg.exp.Add,
    sg.exp.Sub,
    sg.exp.Mul,
    sg.exp.Cast,
    sg.exp.DataType,
    sg.exp.DataTypeParam,
)


def _constant(tree: sg.exp.Expr) -> bool:
    return all(isinstance(n, _CONSTANT) for n in tree.walk())


def _parse(sql: Any) -> sg.exp.Expr | None:
    if not isinstance(sql, str):
        return None
    try:
        tree = sg.parse_one(sql, read=CONDITIONS)
    except sg.errors.ParseError:
        return None
    return tree.unnest() if isinstance(tree, sg.exp.Paren) else tree


def _column(sql: Any) -> str | None:
    """The column `sql` names, when it is a plain column."""
    tree = sql if isinstance(sql, sg.exp.Expr) else _parse(sql)
    if isinstance(tree, sg.exp.Column) and not tree.table:
        return tree.name
    return None


def _columns(sql: Any) -> tuple[str, ...] | None:
    """The columns of a `partition_by` written as `a, b`, or None."""
    if sql is None:
        return ()
    names = [_column(part) for part in str(sql).split(",")] if isinstance(sql, str) else [None]
    return None if None in names else tuple(n for n in names if n)


def _row_conditions(test: Test, col: str) -> set[str]:
    """The row conditions `test` states, as DuckDB SQL, without the NULL
    passes dbt adds: `coalesce(…, TRUE)`, and `col IS NULL OR …` for the one
    column `col`, which the caller knows is never NULL. A NULL pass on another
    column stays: it lets rows through the rest."""
    null_pass = sg.exp.Is(this=sg.exp.column(col), expression=sg.exp.null())
    out = set()
    for c in test_conditions(test, side="requires", table_of=lambda _: None).conditions:
        tree = _parse(c)
        while tree is not None:
            if isinstance(tree, sg.exp.Coalesce) and tree.expressions == [sg.exp.true()]:
                tree = tree.this
            elif isinstance(tree, sg.exp.Or) and tree.this == null_pass:
                tree = tree.expression
            elif isinstance(tree, sg.exp.Paren):
                tree = tree.unnest()
            else:
                break
        if tree is not None:
            out.add(tree.sql(CONDITIONS))
    return out


def constraint_conditions(
    constraint: dict[str, Any], column: str | None, dialect: str = CONDITIONS
) -> Mapped:
    """A contract's constraint (`not_null`, `unique`, `primary_key`, `check`,
    `foreign_key`) as the conditions it guarantees about the model's rows; a
    `check` is SQL in `dialect`, the adapter's."""
    kind = constraint.get("type")
    cols = tuple(_as_list(constraint.get("columns")) or ([column] if column else []))
    if not all(isinstance(c, str) and c for c in cols):
        return Mapped([], "its columns are not column names; dbt still runs it")
    if kind == "not_null" and cols:
        return Mapped([f"{ident(c)} IS NOT NULL" for c in cols], columns=cols)
    if kind == "unique" and cols:
        return Mapped([sv.unique(*cols)], columns=cols)
    if kind == "primary_key" and cols:
        return Mapped([*(f"{ident(c)} IS NOT NULL" for c in cols), sv.unique(*cols)], columns=cols)
    if kind == "check" and constraint.get("expression"):
        try:
            expr = _fragment(constraint["expression"], dialect)
        except ValueError as e:
            return Mapped([], f"sverify cannot read it: {e}; dbt still runs it", cols)
        return Mapped([f"coalesce(({expr}), TRUE)"], columns=cols)
    if kind == "foreign_key":
        return Mapped([], _NO_FOREIGN_KEYS, cols)
    return Mapped([], f"sverify-dbt has no mapping for a {kind} constraint; {_RUNS}", cols)


def constraint_label(constraint: dict[str, Any], column: str | None) -> str:
    cols = constraint.get("columns") or ([column] if column else [])
    expr = constraint.get("expression")
    inner = ", ".join(cols) if cols else (expr or "")
    return f"{constraint.get('type')}({inner})"


def dbt_test(column: str | None, op: str | None, value: str | None, sql: str) -> str:
    """A precondition on one column (`col <op> <value>`, as `Report.needs`
    gives it) as the YAML of a dbt test to add to that column."""
    if op == "IS NOT NULL":
        return "not_null"
    if column is not None and op in ("<", "<=", ">", ">=") and value is not None:
        key = "max_value" if op in ("<", "<=") else "min_value"
        inclusive = "" if op in ("<=", ">=") else ", inclusive: false"
        return f"dbt_utils.accepted_range: {{arguments: {{{key}: {value}{inclusive}}}}}"
    expr = sql.replace("\n", " ").replace('"', '\\"')
    return f'dbt_utils.expression_is_true: {{arguments: {{expression: "{expr}"}}}}'


def needed_test(n: Any) -> tuple[str | None, str]:
    """A `Needed` precondition (`Postcondition.needs`) as a dbt test to add:
    the column it goes on (None for a test on the table) and the test's YAML."""
    on_column = n.op in ("<", "<=", ">", ">=", "IS NOT NULL")
    return (n.column if on_column else None), dbt_test(
        n.column if on_column else None, n.op, n.value, n.sql
    )
