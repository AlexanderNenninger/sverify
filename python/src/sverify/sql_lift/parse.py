"""Parsing and the checks before the lift (`sverify.sql_lift`): `parse`, which
reads the query in the dialect being read, resolves its names and
decorrelates its scalar subqueries, and the checks it runs on the tree:
functions, case, aliases, precedence, `USING` and the export state."""

from __future__ import annotations

import functools
import itertools
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import TYPE_CHECKING, Any, cast

import ibis
import sqlglot as sg
import sqlglot.expressions as sge
from sqlglot.errors import ErrorLevel
from sqlglot.optimizer.qualify import qualify

from sverify import _decorrelation
from sverify._enums import ibis_type
from sverify._unsupported import CLOCKS
from sverify._user_text import did_you_mean
from sverify.plan_json import (
    SqlUnsupported,
    Unsupported,
)
from sverify.sql_lift.arguments import ARGUMENTS, check_arguments
from sverify.sql_lift.scopes import (
    INPUT,
    check_hidden_tables,
    from_items,
    note_qualified,
    resolve_schema_names,
    selects_around,
)
from sverify.sql_lift.surface import (
    CONTEXT,
    PARSE_SCHEMAS,
    USING_KEY,
    _category,
    _current,
    _from_context,
    _function,
    _keywords,
    _normalized,
    _shown,
    _sql,
    context_column,
    full_name,
    named_schema,
    note_spelling,
)
from sverify.sql_lift.toolkit import (
    _AGGREGATES,
    _ONLY_SELECT,
    PARSE_REWRITES,
    _and,
    _conjuncts,
    _find,
)
from sverify.sql_lift.windows import WRITTEN_KEYS, grouping_keys

if TYPE_CHECKING:
    from sqlglot.schema import MappingSchema

    from sverify.sql_lift.surface import Surface
    from sverify.sql_lift.toolkit import Column


@functools.lru_cache(maxsize=1024)
def _sql_type(s: Surface, dtype: Any) -> str:
    """The SQL type SQLGlot resolves an Ibis type's columns with in the
    dialect of `s`, once per type (it was a tenth of each lift's time)."""
    return s.types.from_ibis(ibis_type(dtype)).sql(s.read)


def _tokens(query: str) -> list[Any] | None:
    """The tokens of `query` in the dialect being read, or None where the
    tokenizer refuses it (the parser then reports it)."""
    try:
        return sg.Dialect.get_or_raise(_current().read).tokenize(query)
    except sg.errors.TokenError:
        return None


def _parse_one(s: Surface, query: str, tokens: list[Any] | None) -> sge.Expr:
    """`sg.parse_one(query)` in the dialect `s` reads, at the strict error
    level, from `query`'s `tokens` where the checks already have them: the
    query is tokenized once (it was twice).

    Raises:
        ParseError: SQLGlot cannot parse it.
    """
    if tokens is None:
        return sg.parse_one(query, read=s.read, error_level=ErrorLevel.RAISE)
    parser = sg.Dialect.get_or_raise(s.read).parser(error_level=ErrorLevel.RAISE)
    trees = parser.parse(tokens, query)
    if not trees or trees[0] is None:
        raise sg.errors.ParseError(f"No expression was parsed from '{query}'")
    return sge.Block(expressions=trees) if len(trees) > 1 else trees[0]


def expand_table_shorthand(query: str, tokens: Sequence[Any] | None = None) -> str:
    """`query` with `TABLE t` (`SELECT * FROM t`) written out where a
    query may stand: at the start, after `(`, or as an operand of `UNION`,
    `EXCEPT` or `INTERSECT`. SQLGlot does not parse the shorthand
    (docs/upstream/bugs/SG-6.json); DuckDB's tests use it to compare results.
    Without parentheses, so that a clause after it is the SELECT's (#5340).
    `tokens` are the query's, where the caller has them."""
    from sqlglot.tokens import TokenType

    tokens = _tokens(query) if tokens is None else tokens
    if tokens is None:
        return query
    starts = {TokenType.L_PAREN, TokenType.UNION, TokenType.EXCEPT, TokenType.INTERSECT,
              TokenType.ALL, TokenType.DISTINCT}  # fmt: skip
    names = {TokenType.VAR, TokenType.IDENTIFIER}
    out, last, i = [], 0, 0
    while i < len(tokens):
        tok = tokens[i]
        prev = tokens[i - 1].token_type if i else None
        if tok.token_type == TokenType.TABLE and (prev is None or prev in starts):
            j = i + 1
            if j < len(tokens) and tokens[j].token_type in names:
                while (
                    j + 2 < len(tokens)
                    and tokens[j + 1].token_type == TokenType.DOT
                    and tokens[j + 2].token_type in names
                ):
                    j += 2
                name = query[tokens[i + 1].start : tokens[j].end + 1]
                out += [query[last : tok.start], f"SELECT * FROM {name}"]
                last = tokens[j].end + 1
                i = j
        i += 1
    return "".join(out) + query[last:]


#: DuckDB aggregates the lift does not read, each with its reason (#326).
_UNREAD_AGGREGATES = {
    "arg_min_null": "a NULL argument is a value of the group there, which arg_min skips",
    "arg_max_null": "a NULL argument is a value of the group there, which arg_max skips",
    "arg_min_nulls_last": "its order of NULLs is not modelled",
    "arg_max_nulls_last": "its order of NULLs is not modelled",
    "bitstring_agg": "its result is a BIT string, a type the model lacks",
    "histogram_exact": "its result is a MAP, a type the model lacks",
}


def _check_pipe(s: Surface, tokens: Sequence[Any]) -> None:
    """Refuse pipe syntax, `FROM t |> LIMIT 1 |> WHERE x > 1`: SQLGlot folds its
    steps into one SELECT, which filters before the limit, and reads an ordinal
    of `|> AGGREGATE … GROUP BY 1` as the constant (docs/upstream/bugs/SG-19.json)."""
    from sqlglot.tokens import TokenType

    if any(t.token_type == TokenType.PIPE_GT for t in tokens):
        raise SqlUnsupported(
            f"pipe syntax (|>) is not read in {s.title} SQL",
            hint="write each step as a CTE: WITH a AS (SELECT …), b AS (SELECT … FROM a)",
            issue=s.issue,
            construct="PIPE SYNTAX",
        )


def _check_strings(s: Surface, query: str, tokens: Sequence[Any]) -> None:
    """Refuse two strings side by side, `'a' 'b'`, but where `s.joins_strings` says that
    the dialect joins them. SQLGlot joins them in every dialect, whatever stands between
    (docs/upstream/bugs/SG-22.json), so a forgotten comma, `IN ('a' 'b')`, would be read as
    another list; T-SQL reads the second one as an alias."""
    from sqlglot.tokens import TokenType

    for a, b in itertools.pairwise(tokens):
        if not a.token_type == b.token_type == TokenType.STRING:
            continue
        between = query[a.end + 1 : b.start]
        if s.joins_strings is None or not s.joins_strings.fullmatch(between):
            pair = query[a.start : b.end + 1]
            but = ", unless a line break alone separates them" if s.joins_strings else ""
            raise SqlUnsupported(
                f"{pair if len(pair) <= 60 else pair[:57] + '...'}: two strings side by side "
                f"are not read in {s.title} SQL{but}",
                hint="write a comma between them, or one string",
                issue=s.issue,
                construct="ADJACENT STRINGS",
            )


def _named(around: sge.Expr | None) -> bool:
    """Whether the parentheses `around` a join, or a pair around those, have an
    alias. Then the lift reads the join, else only its first side (#5350)."""
    while isinstance(around, sge.Subquery):
        if around.alias:
            return True
        around = around.parent
    return False


def _check_dropped(tree: sge.Expr) -> None:
    """Refuse the parts of a query SQLGlot keeps where the lift doesn't look, so
    that it would read the query without them (#5329): a clause after a query in
    parentheses, `(SELECT …) LIMIT 1`, and what `count` takes from a `*`,
    `count(* EXCEPT (b))`, `count(DISTINCT *)` or `count(*, a)`, which it read
    as `count(*)`."""
    for node in tree.find_all(sge.Subquery, sge.Count):
        if isinstance(node, sge.Subquery):
            # The lift reads a PIVOT's refusal only off a source of FROM, and takes
            # an UNPIVOT for the whole node, without the joins beside it.
            pivots = node.args.get("pivots") or []
            source = isinstance(node.parent, sge.From | sge.Join)
            lost = bool(node.args.get("joins")) or not all(p.args.get("unpivot") for p in pivots)
            unread = lost and not source
            if not isinstance(node.this, sge.Query | sge.Table | sge.Values):
                raise SqlUnsupported(
                    f"{_keywords(node.this)} in parentheses is not supported: only a query is",
                    hint="write it as a SELECT",
                    construct=_category(node.this),
                )
            if node.args.get("joins") and isinstance(node.parent, sge.From):
                raise SqlUnsupported(
                    "a join in a query that starts with FROM is not supported yet",
                    hint="write the SELECT first: SELECT … FROM (…) AS q JOIN …",
                    construct="JOIN",
                )
            if node.args.get("joins") and not _named(node.parent):
                raise SqlUnsupported(
                    "a join in parentheses that starts with a query and has no alias is not "
                    "supported yet",
                    hint="give the parentheses an alias: (… JOIN …) AS s",
                    construct="JOIN",
                )
            for arg, value in node.args.items():
                if value and (arg not in ARGUMENTS["Subquery"] or (arg == "pivots" and unread)):
                    clause = {"order": "ORDER BY", "pivots": "PIVOT"}.get(
                        arg, arg.rstrip("_").upper()
                    )
                    raise SqlUnsupported(
                        f"{clause} after a query in parentheses is not supported yet",
                        hint=f"write the {clause} inside the parentheses, or select from the "
                        f"query: SELECT * FROM (…) AS q {clause} …",
                        construct="SUBQUERY",
                    )
            continue
        star = node.this
        distinct = isinstance(star, sge.Distinct)
        if distinct:
            star = next(iter(star.expressions), None)
        if isinstance(star, sge.Star) and (distinct or node.expressions or any(star.args.values())):
            raise SqlUnsupported(
                f"{_shown(node)} is not supported yet; it doesn't count every row, as "
                "count(*) does",
                hint="count the rows of SELECT DISTINCT a, … WHERE a IS NOT NULL AND …, in a CTE"
                if distinct
                else "name the columns: count(CASE WHEN a IS NOT NULL AND … THEN 1 END)",
                construct=_category(node),
            )


def _check_ignored(tree: sge.Expr) -> None:
    """Refuse what the lift read past (#5329) although it knows each argument
    (`check_arguments`): a value of one, or two that don't go together, and a sort
    key that names a column its `* REPLACE` or `* RENAME` makes: DuckDB sorts by
    the new column, the lift by the table's (#5337). Keep how each grouping key
    is written, for `_grouping_sets` (#5338)."""

    def refuse(what: str, node: sge.Expr, hint: str) -> None:
        raise SqlUnsupported(
            f"{what} is not supported", hint=hint, construct=_category(node), sql=_shown(node)
        )

    for node in tree.find_all(sge.Group, sge.Select, sge.DataType):
        if isinstance(node, sge.DataType):
            if node.this in (sge.DType.ENUM, sge.DType.ENUM8, sge.DType.ENUM16):
                # Read as text, it lost its order and its values (#5377).
                refuse("a cast to an ENUM", node, "write its order as a number: CASE s WHEN …")
        elif isinstance(node, sge.Group):
            if node.args.get("all") is False:
                refuse("GROUP BY DISTINCT", node, "drop the DISTINCT, and select DISTINCT rows")
            if node.args.get("all") and node.expressions:
                # SQLGlot reads the `UNION (SELECT …)` after it as a key, a call of `union`.
                refuse(
                    "GROUP BY ALL with UNION (SELECT …) after it",
                    node,
                    "put the first query in parentheses too: (SELECT … GROUP BY ALL) UNION (…)",
                )
            node.meta[WRITTEN_KEYS] = [_written(k) for k in grouping_keys(node)]
        elif (order := node.args.get("order")) is not None:
            made = star_names(node)
            for o in order.expressions:
                key = o.this.unnest()
                if isinstance(key, sge.Column) and not key.table and key.name.lower() in made:
                    refuse(
                        f"ORDER BY {_shown(key)}, a column its * REPLACE or * RENAME makes,",
                        node,
                        "sort in a SELECT around it, or by the column's position",
                    )


def _written(key: sge.Expr) -> str:
    """A grouping key as the query names it, in one spelling for the names that
    DuckDB takes for one: without parentheses, quotes and case."""
    key = key.unnest()
    if isinstance(key, sge.Column):
        return ".".join(p.name for p in key.parts).lower()
    key = key.copy()
    for name in key.find_all(sge.Identifier):
        name.set("quoted", False)
    return _sql(key).lower()


def star_names(select: sge.Expr) -> set[str]:
    """The names, lowercased, that a `* REPLACE (…)` or `* RENAME (…)` among
    `select`'s items gives."""
    stars = [e.this if isinstance(e, sge.Column) else e for e in select.expressions]
    return {
        made.alias.lower()
        for star in stars
        if isinstance(star, sge.Star)
        for arg in ("replace", "rename")
        for made in star.args.get(arg) or []
    }


def _position(key: sge.Expr) -> sge.Expr:
    """`key`, or the integer literal it is in parentheses: the engines take `(2)`
    for the position 2 (#5336). `-(-2)` is one in DuckDB and a constant in
    Spark, so it is refused."""
    inner, minuses = key, 0
    while isinstance(inner, sge.Paren | sge.Neg):
        minuses += isinstance(inner, sge.Neg)
        inner = inner.this
    if not isinstance(inner, sge.Literal) or inner.is_string or not inner.this.isdigit():
        return key
    if minuses and minuses % 2 == 0:
        raise SqlUnsupported(
            f"the sort or grouping key {_shown(key)} is not supported",
            hint=f"write the position {inner.this}, or drop the key",
            construct=_category(key),
        )
    return key if minuses else inner


def _positions(tree: sge.Expr) -> None:
    """Write each ORDER BY and GROUP BY position of a query as the plain integer
    the lift reads as one."""
    for query in tree.find_all(sge.Query):
        order, group = query.args.get("order"), query.args.get("group")
        for o in order.expressions if order is not None else ():
            o.set("this", _position(o.this))
        # `(1)` alone in GROUPING SETS is a set of one key, which the lift reads.
        for keys in group.find_all(sge.Group, sge.Cube, sge.Rollup, sge.Tuple) if group else ():
            if keys.expressions:
                keys.set("expressions", [_position(k) for k in keys.expressions])


#: What may follow a whole sort or grouping key.
_AFTER_KEY = frozenset(
    {",", ")", ";", "ASC", "DESC", "NULLS", "LIMIT", "OFFSET", "FETCH", "HAVING", "QUALIFY"}
    | {"ORDER BY", "UNION", "EXCEPT", "INTERSECT", "WINDOW"}
)


def _check_plus_key(s: Surface, tokens: Sequence[Any]) -> None:
    """Refuse a query's sort or grouping key `+2` or `+c`. SQLGlot drops the plus
    (SG-12), which leaves the position 2, and the output column `c`; DuckDB
    reads a constant, and the input's `c` (#5336). A window has no positions
    and reads no output column."""
    from sqlglot.tokens import TokenType as T

    signs = {T.L_PAREN, T.PLUS, T.DASH}
    for i, token in enumerate(tokens):
        if token.token_type != T.PLUS:
            continue
        first, last = i, i
        while first and tokens[first - 1].token_type in signs:
            first -= 1
        while last + 1 < len(tokens) and tokens[last].token_type in signs:
            last += 1
        operand, signed = tokens[last], tokens[first:last]
        number = operand.token_type == T.NUMBER
        name = operand.token_type == T.IDENTIFIER or operand.text.isidentifier()
        end = last + 1
        while end < len(tokens) and tokens[end].token_type == T.R_PAREN:
            end += 1
        if end < len(tokens) and tokens[end].text.upper() not in _AFTER_KEY:
            continue
        clause = _key_clause(tokens, first)
        minus = any(t.token_type == T.DASH for t in signed)
        if (number and clause) or (name and not minus and clause == T.ORDER_BY):
            raise SqlUnsupported(
                f"the sort or grouping key +{operand.text} is not read in {s.title} SQL: "
                "SQLGlot drops the plus (SG-12)",
                hint="write a position or an output column without the +, and an input column "
                "with its table's name",
                construct="UNARY PLUS",
            )


def _key_clause(tokens: Sequence[Any], start: int) -> Any | None:
    """The ORDER BY or GROUP BY (a token type) of a query whose list a key that
    starts at `start` stands in, also inside a grouping set; None elsewhere, as
    in a call's arguments, a select item or a window."""
    from sqlglot.tokens import TokenType as T

    if not start or not (
        tokens[start - 1].token_type in {T.ORDER_BY, T.GROUP_BY, T.COMMA}
        # `CUBE (+1)`: its parenthesis counts as one of the key's.
        or tokens[start - 1].text.upper() in _SETS
    ):
        return None
    depth, clause = 0, None
    for k in range(start - 1, -1, -1):
        kind = tokens[k].token_type
        if kind == T.R_PAREN:
            depth += 1
        elif depth:
            depth -= kind == T.L_PAREN
        elif clause is not None:
            if kind == T.L_PAREN:
                return None  # a window's or an aggregate's own ORDER BY
            if kind in {T.SELECT, T.FROM, T.UNION, T.EXCEPT, T.INTERSECT, T.VALUES, T.TABLE}:
                return clause
        elif kind in {T.ORDER_BY, T.GROUP_BY}:
            clause = kind
        elif kind == T.L_PAREN:
            before = tokens[k - 1] if k else None
            grouping = before is not None and (
                before.text.upper() in _SETS or before.token_type in {T.L_PAREN, T.COMMA}
            )
            if not grouping:
                return None
        elif kind == T.SELECT:
            return None
    return clause


#: What opens a list of grouping keys in GROUP BY.
_SETS = frozenset({"ROLLUP", "CUBE", "GROUPING SETS", "SETS"})


def parse(query: str, schemas: Mapping[str, Any]) -> sge.Select | sge.SetOperation:
    """`query` parsed in the dialect being read (`reading`), at SQLGlot's
    strict error level, with every name resolved (`qualify`) against the
    tables `schemas` (Ibis schemas by table name), and each correlated
    scalar subquery decorrelated (`_decorrelate`). The lift types every
    expression by the profile; SQLGlot's typing runs only to check a key of
    a decorrelated subquery that is not a table's column.

    Raises:
        Unsupported: SQLGlot cannot parse the query, or a name in it is not
            a column or table of the inputs.
    """
    s = _current()
    # Tokenized once, for every check and the shorthand (it was four times).
    tokens = _tokens(query)
    if tokens is not None:
        _check_pipe(s, tokens)
        _check_plus_key(s, tokens)
        _check_strings(s, query, tokens)
        for check in s.checks:
            check(query, tokens)
    expanded = expand_table_shorthand(query, tokens)
    if expanded != query:
        query, tokens = expanded, None
    try:
        tree = _parse_one(s, query, tokens)
    except sg.errors.ParseError as e:
        raise Unsupported(
            f"cannot parse the SQL as {s.title}'s: {str(e).splitlines()[0]}; check that "
            f"{s.title} runs it, or write the step in Ibis",
            construct="SQL SYNTAX",
        ) from e
    note_spelling(tree, query)
    # A query in parentheses is the query: `(SELECT …)`, and `TABLE t`
    # alone, which the shorthand writes so (#4351, L65).
    while isinstance(tree, sge.Subquery) and all(
        v is None or k == "this" for k, v in tree.args.items()
    ):
        tree = tree.this
    token = PARSE_SCHEMAS.set(schemas)
    try:
        # Refused before any rewrite, the dialect's too, can drop it (#4351,
        # L31, L32: a decorrelated subquery lost its USING SAMPLE).
        if any(n.args.get("sample") for n in tree.walk()):
            raise SqlUnsupported(
                "SAMPLE is not supported yet",
                hint="sample the input before sverify reads it, or write the step in Ibis",
                construct="SAMPLE",
            )
        _check_dropped(tree)
        # The dialect's rewrites first: they settle what a node means (Spark's
        # `CAST` arrives as SQLGlot's `TryCast`), so the rules judge the tree as read.
        for rewrite in s.rewrites:
            tree = rewrite(tree)
        if s.rules is not None:
            _check_rules(s, tree)
        check_arguments(tree)
        _check_ignored(tree)
        _positions(tree)
        present = {type(n) for n in tree.walk()}
        for rewrite, on in PARSE_REWRITES:
            if on is None or any(issubclass(t, on) for t in present):
                tree = rewrite(tree)
                present = {type(n) for n in tree.walk()}
    finally:
        PARSE_SCHEMAS.reset(token)
    # A CTE of the name would capture the context's read (#4351, L2).
    names = [t.name for t in tree.find_all(sge.Table)] + [c.alias for c in tree.find_all(sge.CTE)]
    if any(n.lower() == CONTEXT for n in names):
        raise SqlUnsupported(
            f"{CONTEXT} is the name of the input sverify supplies for CURRENT_TIMESTAMP "
            "and CURRENT_DATE",
            hint="give the table or CTE another name",
            construct="TABLE",
            sql=CONTEXT,
        )
    if s.context is not None:
        tree = tree.transform(_from_context, copy=False)
    # One walk for the calls: a clock or random function SQLGlot knows is
    # refused wherever it is, else the first call it does not know that the
    # lift refuses.
    unread: SqlUnsupported | None = None
    for node in tree.find_all(*_NONDETERMINISTIC_FUNCS, sge.Anonymous):
        if not isinstance(node, sge.Anonymous):
            raise _nondeterministic(node)
        unread = unread or _unread_call(s, node)
    if unread is not None:
        raise unread
    if s.case_sensitive:
        _check_case(s, tree, schemas)
    resolve_schema_names(tree, {id(t) for t in tables_read(tree)})
    _resolve_tables(tree, schemas)
    _check_aliases(s, tree, schemas)
    _check_using(s, tree, schemas)
    _check_predicate_precedence(s, tree, query)
    _check_export_state(tree, query)
    _check_rejected(s, tree, schemas)
    catalog = named_schema(
        {n: {col: _sql_type(s, t) for col, t in schema.items()} for n, schema in schemas.items()},
        s.read,
    )
    _keep_case(tree)
    nested = _mark_written(tree)
    _check_star_lists(tree, catalog, s.read)
    try:
        tree = qualify(
            tree,
            schema=catalog,
            dialect=s.read,
            validate_qualify_columns=True,
            quote_identifiers=False,
        )
    except sg.errors.OptimizeError as e:
        message = str(e).splitlines()[0]
        missing = re.search(r"Column '([^']+)' could not be resolved", message)
        close = (
            did_you_mean(missing[1], [c for schema in schemas.values() for c in schema])
            if missing
            else ""
        )
        raise SqlUnsupported(
            f"cannot resolve the SQL's names: {message}",
            hint="check the table and column names against the schemas you declared" + close,
            construct="NAME RESOLUTION",
        ) from e
    if not isinstance(tree, sge.Select | sge.SetOperation):
        raise Unsupported(_ONLY_SELECT.format(type(tree).__name__), construct=_keywords(tree))
    if nested:
        check_hidden_tables(s, tree, schemas, catalog)
    _one_spelling(tree)
    if s.context is not None:
        _join_context(s, tree)
    _own_keys(s, tree)
    _decorrelate(tree, catalog, s.read)
    return tree


def _join_context(s: Surface, tree: sge.Expr) -> None:
    """Read an opaque clock (`Surface.context`) as a column of the context, whose one row
    is cross-joined once to the SELECT that gives it as an output (ruling 632). The model
    has no value for it, so every other use is refused, and so is an output of a SELECT
    that groups, aggregates or takes DISTINCT: those would compare it."""
    assert s.context is not None
    opaque = {c for c, t in s.context.items() if ibis.dtype(t).is_binary()}
    if not opaque:
        return
    # `qualify` has folded every name's case.
    context = sge.to_identifier(_normalized(CONTEXT), quoted=True)
    for sub in [n for n in tree.find_all(sge.Subquery) if CONTEXT in n.meta]:
        written = sub.meta[CONTEXT]
        col = context_column(written)
        if col not in opaque:
            continue
        item = sub.parent if isinstance(sub.parent, sge.Alias) else sub
        select = item.parent
        output = isinstance(select, sge.Select) and item.arg_key == "expressions"
        if not output or select.args.get("distinct") or _groups(select):
            what = "in a SELECT that groups, aggregates or takes DISTINCT" if output else "here"
            raise SqlUnsupported(
                f"{_shown(written)} is not read {what}: {s.title} SQL's clock is of a type "
                "whose value is not read yet, so a SELECT may only give it as an output column",
                hint="pass the time in as a column or a constant",
                issue=s.issue,
                construct="function current_timestamp",
                sql=_shown(written),
            )
        source = sge.Table(this=context.copy())
        source.meta[INPUT] = True
        from_ = select.args.get("from_")
        if from_ is None:
            select.set("from_", sge.From(this=source))
        elif not any(
            j.this.name == context.name for j in [from_, *(select.args.get("joins") or [])]
        ):
            select.append("joins", sge.Join(this=source, kind="CROSS"))
        sub.replace(sge.column(_normalized(col), table=context.copy()))


def _groups(select: sge.Select) -> bool:
    """Whether `select` groups or aggregates its rows."""
    if select.args.get("group") or select.args.get("having"):
        return True
    return any(
        isinstance(n, sge.AggFunc) and not isinstance(n.parent, sge.Window)
        for n in select.find_all(sge.AggFunc)
        if n.find_ancestor(sge.Select) is select
    )


def _check_star_lists(tree: sge.Expr, catalog: MappingSchema, read: str) -> None:
    """Refuse a name in a star's `EXCLUDE`, `EXCEPT`, `REPLACE` or `RENAME` that is
    no column of the star: `qualify` passes over it, so a misspelt name left the column in
    the output (#5408). The star's columns are those `qualify` expands it to,
    alone in its SELECT; where it can't, the star is refused later. A name listed
    twice is refused too, as the engines do. DuckDB runs a `RENAME` of a name that
    isn't there and changes nothing; that is refused as the misspelling it is."""
    for at, item in enumerate(tree.walk()):
        if not isinstance(item, sge.Star):
            continue
        leave = "EXCEPT" if " EXCEPT (" in item.sql(dialect=read) else "EXCLUDE"
        listed = [(leave, n) for n in item.args.get("except_") or []]
        listed += [("REPLACE", n) for n in item.args.get("replace") or []]
        listed += [("RENAME", n.this) for n in item.args.get("rename") or []]
        if not listed or item.find_ancestor(sge.Select) is None:
            continue
        copy = tree.copy()
        star = next(itertools.islice(copy.walk(), at, None))
        select = cast(sge.Select, star.find_ancestor(sge.Select))
        for key in ("except_", "replace", "rename"):
            star.set(key, None)
        alone = star.parent if isinstance(star.parent, sge.Column) else star
        select.set("expressions", [alone])
        for clause in ("group", "having", "order", "distinct", "qualify"):
            select.set(clause, None)
        # A column list around the query, `(SELECT * …) q(k)`, would name them.
        around: Any = select
        while (around := around.parent) is not None:
            if isinstance(alias := around.args.get("alias"), sge.TableAlias):
                alias.set("columns", None)
        try:
            qualify(copy, schema=catalog, dialect=read, validate_qualify_columns=False)
        except sg.errors.OptimizeError:
            continue  # The query's own `qualify` says why.
        if select.is_star:
            continue
        columns = {_normalized(n) for n in select.named_selects}
        # Each with its table, a USING key with both: `EXCLUDE (t.a)`.
        owned = {
            (_normalized(c.table), _normalized(e.alias_or_name))
            for e in select.expressions
            for c in e.find_all(sge.Column)
        }
        # DuckDB gives a USING key as its first table's column that no EXCLUDE
        # names, and passes over a RENAME of another table's (#5550).
        left_out = {
            (_normalized(n.table), _normalized(n.name))
            for n in item.args.get("except_") or []
            if isinstance(n, sge.Column)
        }
        keys = {
            _normalized(e.alias_or_name): [t for t in tables if (t, name) not in left_out]
            for e in select.expressions
            if len(tables := [_normalized(c.table) for c in e.find_all(sge.Column)]) > 1
            and (name := _normalized(e.alias_or_name))
        }
        seen: list[tuple[str, str, str]] = []
        for word, node in listed:
            name = _normalized(node.alias_or_name)
            table = _normalized(node.table) if isinstance(node, sge.Column) and node.table else ""
            if name not in columns or (table and (table, name) not in owned):
                raise SqlUnsupported(
                    f"* {word} ({_shown(node)}): the * gives no column "
                    f"{_sql(node) if table else node.alias_or_name}",
                    hint="check the name"
                    + ("" if name in columns else did_you_mean(name, sorted(columns))),
                    construct="SELECT",
                )
            if word == "RENAME" and table and table != (keys.get(name) or [table])[0]:
                raise SqlUnsupported(
                    f"* RENAME ({_shown(node)}): the * gives the join's key {node.name} as "
                    f"{keys[name][0]}.{node.name}, and DuckDB renames nothing",
                    hint=f"write RENAME ({node.name} AS …)",
                    construct="SELECT",
                )
            # `a` is every table's `a`; DuckDB takes the last of two RENAMEs.
            if any(
                name == other and (not table or not its or table == its)
                for before, its, other in seen
                if (before, word) != ("RENAME", "RENAME")
            ):
                raise SqlUnsupported(
                    f"* {word} ({_shown(node)}): the * lists {node.alias_or_name} twice",
                    hint="name each column once",
                    construct="SELECT",
                )
            seen.append((word, table, name))


#: The mark on a `COALESCE` the query writes, before `qualify` adds its own.
_WRITTEN = "sverify_written"


def _one_spelling(tree: sge.Expr) -> None:
    """Quote a column's name only where the name needs it. `qualify` has settled
    the case, and quotes say nothing more, but SQLGlot takes `"a"` and `a` for two
    expressions, so a grouping key was not found under the other (#5382)."""
    for col in tree.find_all(sge.Column):
        for part in col.parts:
            if isinstance(part, sge.Identifier):
                part.set("quoted", sge.SAFE_IDENTIFIER_RE.match(part.name) is None)


#: The column whose name's case a USING key's output has, on its `COALESCE`.
_NAMED_BY = "sverify_named_by"


def _own_keys(s: Surface, tree: sge.Expr) -> None:
    """Mark the key of USING and NATURAL joins, which `qualify` writes as the
    `COALESCE` of every joined source's `k`, with the arguments the engines
    read (`USING_KEY`). Along the joins an inner or LEFT one keeps the key, a
    RIGHT one takes the right column, and a FULL one gives the COALESCE of the
    key so far and the right column; after a FULL join DuckDB keeps every
    source's (`Surface.full_key_of_all`). The values are those of the whole
    COALESCE; the type is not where the columns' types differ (#4351). The key's
    first column gives the output its name's case (`_NAMED_BY`)."""
    for c in tree.find_all(sge.Coalesce):
        columns = [c.this, *c.expressions]
        if (
            c.meta.get(_WRITTEN)
            or not all(isinstance(k, sge.Column) and k.name == c.this.name for k in columns)
            or len({k.table for k in columns}) != len(columns)
        ):
            continue
        sides = _sides(c, c.this.table)
        key, full = [0], False
        for i, k in enumerate(columns[1:], 1):
            side = sides.get(k.table, "FULL")
            if side == "RIGHT":
                key, full = [i], False
            elif side == "FULL":
                key, full = [*key, i], True
        c.meta[_NAMED_BY] = columns[key[0]]
        if not (full and s.full_key_of_all):
            c.meta[USING_KEY] = key


def _sides(node: sge.Expr, table: str) -> dict[str, str]:
    """Each joined source's side (`"LEFT"`, `"RIGHT"`, `"FULL"` or `""`) in
    the SELECT that binds `table` where `node` is: the nearest around it with
    that source, which for a correlated subquery's key is an outer one."""
    for select in selects_around(node):
        if table in {n.alias_or_name for n in from_items(select)}:
            joins = select.args.get("joins") or []
            return {j.this.alias_or_name: (j.side or "").upper() for j in joins}
    return {}


def _decorrelate(tree: sge.Expression, catalog: MappingSchema, read: str) -> None:
    """Rewrite each correlated scalar subquery as a left join with its
    aggregates grouped by the correlated keys (#3119):

        o.x < (SELECT 0.2 * AVG(r.y) FROM r WHERE r.k = o.a AND p)

    reads `o.x < (0.2 * __sq0.__a0)` over `LEFT JOIN (SELECT r.k AS __k0,
    AVG(r.y) AS __a0 FROM r WHERE p GROUP BY r.k) AS __sq0 ON __sq0.__k0 =
    o.a`. The grouped side has one row per key, so each outer row is kept
    once. A key with no rows reads each aggregate's value over no rows:
    NULL, and 0 for COUNT (`COALESCE(__a0, 0)`). The expression around the
    aggregates is evaluated in the outer query, once per row, as in the SQL.

    What lifts: a subquery of one expression of COUNT, SUM, AVG, MIN and MAX,
    with no GROUP BY, HAVING, DISTINCT, ORDER BY or LIMIT, whose WHERE reads
    the enclosing query only in conjuncts `r.k = o.a` of keys of one type
    (integers and decimals mix) other than a float, where grouping and `=`
    agree; in the WHERE or SELECT list of an enclosing SELECT that does not
    aggregate. Any other correlated scalar subquery is refused by name.

    The plan may raise on more inputs than the SQL, never on fewer, and never
    gives another value (ruling 388): the grouped side reads every row of `r`
    that `p` keeps, as DuckDB evaluates it, whatever keys the outer rows ask
    for, so nothing of the outer query is pushed into it."""
    from sqlglot.optimizer.annotate_types import annotate_types
    from sqlglot.optimizer.scope import traverse_scope

    # Most queries have no subquery in an expression: no scopes to build.
    if all(isinstance(q.parent, sge.From | sge.Join) for q in tree.find_all(sge.Subquery)):
        return
    found = []
    for sc in traverse_scope(tree):
        sub, outer = sc.expression, sc.parent
        wrapper = sub.parent
        if (
            sc.is_correlated_subquery
            and outer is not None
            and isinstance(sub, sge.Select)
            and isinstance(wrapper, sge.Subquery)
            and not isinstance(wrapper.parent, sge.In | sge.Exists | sge.Any | sge.All)
        ):
            found.append((sc, sub, wrapper, outer))
    if not found:
        return
    annotated = False

    def typed(c: sge.Column, sources: Mapping[str, Any]) -> sge.DataType | None:
        """The type of the key `c`: a table's column from `catalog`, and any
        other (a derived table's) from SQLGlot's typing of the whole query,
        run at most once: it was a quarter of each such lift's time."""
        nonlocal annotated
        src = sources.get(c.table)
        if isinstance(src, sge.Table):
            t = catalog.get_column_type(src, c)
            if not t.is_type(sge.DType.UNKNOWN):
                return t
        if not annotated:
            annotate_types(tree, schema=catalog, dialect=read)
            annotated = True
        return c.type

    taken = {t.alias_or_name for t in tree.find_all(sge.Table, sge.Subquery)}
    for n, (sc, sub, wrapper, outer) in enumerate(found):

        def unlifted(why: str, sub: sge.Select = sub) -> SqlUnsupported:
            return SqlUnsupported(
                _decorrelation.unlifted(why),
                hint="write (SELECT agg(…) FROM r WHERE r.k = o.k AND …), or compute the "
                "aggregate per key in a subquery and join it",
                construct="CORRELATED SUBQUERY",
                sql=_shown(sub),
            )

        def inside(c: sge.Column, sc: Any = sc) -> bool:
            return c.table in sc.sources

        query = outer.expression
        if not isinstance(query, sge.Select) or query.args.get("from_") is None:
            raise unlifted("outside a SELECT … FROM")
        # The clause of `query` that holds the subquery.
        clause: sge.Expr = wrapper
        while clause.parent is not query and clause.parent is not None:
            clause = clause.parent
        if clause.arg_key not in ("where", "expressions"):
            raise unlifted("outside the WHERE and the SELECT list")
        # The join comes before a GROUP BY: a WHERE filters the rows it groups,
        # but the SELECT list of a query that aggregates reads groups.
        if clause.arg_key == "expressions" and (
            query.args.get("group")
            or any(
                f.find_ancestor(sge.Select) is query
                for e in query.expressions
                for f in e.find_all(*_AGGREGATES)
            )
        ):
            raise unlifted("in the SELECT list of a query that aggregates")
        if wrapper.find_ancestor(*_AGGREGATES, sge.Window, sge.Select) is not query:
            raise unlifted("inside an aggregate or a window")
        for arg in ("with_", "group", "having", "distinct", "order", "limit", "offset", "qualify"):
            if sub.args.get(arg):
                raise unlifted(f"with {arg.rstrip('_').upper()}")
        if len(sub.expressions) != 1 or isinstance(sub.expressions[0], sge.Star):
            raise unlifted("of several columns")
        item = sub.expressions[0].unalias()
        aggs = list(item.find_all(*_AGGREGATES))
        if not aggs or any(type(a) not in _decorrelation.AGGREGATES for a in aggs):
            raise unlifted(
                f"of {_shown(item)} (an expression of COUNT, SUM, AVG, MIN and MAX lifts)"
            )
        if item.find(sge.Subquery, sge.Window) or not all(
            inside(c) and c.find_ancestor(*_AGGREGATES) for c in item.find_all(sge.Column)
        ):
            raise unlifted(f"of {_shown(item)}, which reads columns outside its aggregates")
        where = sub.args.get("where")
        if sub.args.get("from_") is None:
            raise unlifted("without FROM")
        # A JOIN's ON may read only the subquery's own columns.
        for part in (sub.args["from_"], *(sub.args.get("joins") or [])):
            if any(
                c.find_ancestor(sge.Select) is sub and not inside(c)
                for c in part.find_all(sge.Column)
            ):
                raise unlifted(f"reading the outer query in {_shown(part)}")
        plain: list[sge.Expression] = []
        keys: dict[str, sge.Column] = {}
        pairs: list[tuple[str, sge.Column]] = []
        for c in _conjuncts(where.this) if where is not None else []:
            if all(inside(col) for col in c.find_all(sge.Column)):
                plain.append(c)
                continue
            sides = [c.this, c.expression] if isinstance(c, sge.EQ) else []
            mine = [x for x in sides if isinstance(x, sge.Column) and inside(x)]
            theirs = [
                x
                for x in sides
                if isinstance(x, sge.Column) and not inside(x) and x.table in outer.sources
            ]
            if len(mine) != 1 or len(theirs) != 1:
                raise unlifted(f"with {_shown(c)} (only r.k = o.k may read the outer query)")
            a, b = typed(mine[0], sc.sources), typed(theirs[0], outer.sources)
            if not _decorrelation.keys_agree(a, b):
                why = _decorrelation.key_mismatch(a, b)
                raise unlifted(f"with {_shown(c)}, {why}")
            keys.setdefault(mine[0].sql(), mine[0])
            pairs.append((mine[0].sql(), theirs[0]))
        if not pairs:
            raise unlifted("with no r.k = o.k in its WHERE")
        alias = f"__sq{n}"
        while alias in taken:
            alias = f"_{alias}"
        taken.add(alias)
        names = {s: f"__k{i}" for i, s in enumerate(keys)}
        grouped = sge.Select(
            expressions=[
                *(sge.alias_(k.copy(), names[s]) for s, k in keys.items()),
                *(sge.alias_(a.copy(), f"__a{j}") for j, a in enumerate(aggs)),
            ],
            from_=sub.args["from_"].copy(),
            joins=[j.copy() for j in sub.args.get("joins") or []],
            where=sge.Where(this=_and([c.copy() for c in plain])) if plain else None,
            group=sge.Group(expressions=[k.copy() for k in keys.values()]),
        )
        on = _and(
            [sge.EQ(this=sge.column(names[s], table=alias), expression=o.copy()) for s, o in pairs]
        )
        named = sge.TableAlias(this=sge.to_identifier(alias))
        query.append(
            "joins", sge.Join(this=sge.Subquery(this=grouped, alias=named), side="LEFT", on=on)
        )
        value = sge.Paren(this=item.copy())
        for j, a in enumerate(list(value.find_all(*_AGGREGATES))):
            col = sge.column(f"__a{j}", table=alias)
            empty = _decorrelation.AGGREGATES[type(a)]
            if empty is not None:
                col = sge.Coalesce(this=col, expressions=[sge.convert(empty)])
            a.replace(col)
        # In the SELECT list, `qualify` names the subquery itself.
        if wrapper.alias:
            value = sge.alias_(value, wrapper.args["alias"].this.copy())
        wrapper.replace(value)


def _keep_case(tree: sge.Expr) -> None:
    """Note each alias's name as written (`shown`) before `qualify` folds
    its case: the output column it defines keeps that case (#3116)."""
    for node in tree.find_all(sge.Alias, sge.TableAlias):
        idents = [node.args.get("alias")] if isinstance(node, sge.Alias) else node.columns
        for ident in idents:
            if isinstance(ident, sge.Identifier):
                ident.meta["shown"] = ident.this
    # A sort key's names as written: `qualify` writes an ordinal as the
    # output's alias, which it makes up for an expression (`_names_output`).
    for node in tree.find_all(sge.Ordered):
        for col in node.find_all(sge.Column):
            col.meta["written"] = True


def _shown_name(e: sge.Expression, scope: list[Column]) -> str | None:
    """The case DuckDB shows the output column `e` with: an alias's as
    written, a column's as its definition has it, else None (`name`'s).
    Either must name `e` in another case: `qualify` rewrites a CTE's column
    list `r0(x)` as `col0 AS x`, whose `x` is not `col0`'s."""
    shown = None
    if isinstance(e, sge.Alias) and (written := e.args["alias"].meta.get("shown")) is not None:
        shown = written
    elif (
        isinstance(col := e.unalias().meta.get(_NAMED_BY, e.unalias()), sge.Column)
        and len(found := _find(col, scope)) == 1
    ):
        shown = scope[found[0]].shown
    return shown if shown is not None and _normalized(shown) == e.alias_or_name else None


def _names_output(e: sge.Expression) -> bool:
    """Whether DuckDB's output column `e` has its `alias_or_name`: an alias
    written in the query (`_note_shown`), or a bare column."""
    if isinstance(e, sge.Alias) and e.args["alias"].meta.get("shown") is not None:
        return True
    return isinstance(e.unalias(), sge.Column)


def _check_rules(s: Surface, tree: sge.Expr) -> None:
    """Refuse a construct the dialect has no fact for (`Surface.rules`). A
    context read passes where the dialect has a context: its fact is the one
    `Surface.context` cites."""
    assert s.rules is not None
    for node in tree.walk():
        name = type(node).__name__
        if s.context is not None and context_column(node) is not None:
            continue
        if name not in s.rules and name not in s.syntax:
            raise SqlUnsupported(
                f"{_shown(node)} is not read in {s.title} SQL yet: no {s.title} fact "
                "states what it computes",
                issue=s.issue,
                construct=_category(node),
                sql=_shown(node),
            )


def _check_case(s: Surface, tree: sge.Expr, schemas: Mapping[str, Any]) -> None:
    """Refuse inputs and CTEs whose names differ only in case, and a name that matches
    an input's table or column, a CTE or an alias only in another case: the
    engine resolves names by their exact case (`Surface.case_sensitive`),
    SQLGlot without it."""
    # Within one table, or among the tables and CTEs, names that differ only
    # in case are refused: of a CTE `T` beside a table `t`, the engine reads
    # `t` as the table and the lift as the CTE (#4351, L34). Across tables,
    # columns are read where the reference says which table's: qualified, by
    # the exact name that table has.
    relations = [*schemas, *(c.alias for c in tree.find_all(sge.CTE))]
    for names in (relations, *(list(schema) for schema in schemas.values())):
        seen: dict[str, str] = {}
        for name in sorted(set(names)):
            if (other := seen.setdefault(name.lower(), name)) != name:
                raise Unsupported(
                    f"the names {other} and {name} differ only in case, which SQLGlot "
                    f"does not tell apart and {s.title} does here: rename one",
                    construct="NAME RESOLUTION",
                )
    inputs = set(schemas) | {c for schema in schemas.values() for c in schema}
    spellings: dict[str, set[str]] = {}
    for c in inputs - set(schemas):
        spellings.setdefault(c.lower(), set()).add(c)
    tables = {t.alias_or_name: schemas.get(t.name) for t in tree.find_all(sge.Table)}
    for col in tree.find_all(sge.Column):
        if len(spellings.get(col.name.lower(), ())) < 2:
            continue
        schema = tables.get(col.table) if col.table else None
        if schema is None or col.name not in schema:
            names = ", ".join(sorted(spellings[col.name.lower()]))
            raise Unsupported(
                f"{_shown(col)} could name any of {names}, "
                f"which differ only in case: SQLGlot does not tell them apart and {s.title} "
                "does here: write it qualified with the table that has it",
                hint="qualify the column with the table that has it, in that table's case",
                construct="NAME RESOLUTION",
            )
    defined = inputs | {a.alias for a in tree.find_all(sge.Alias) if a.alias}
    for a in tree.find_all(sge.TableAlias):
        defined |= {a.name, *(c.name for c in a.columns)}
    folded = {n.lower(): n for n in defined if n}
    for node in tree.find_all(sge.Column, sge.Table):
        table = node.text("table") if isinstance(node, sge.Column) else ""
        for name in (node.name, table):
            if name and name not in defined and name.lower() in folded:
                raise SqlUnsupported(
                    f"{name} matches {folded[name.lower()]} only in another case, and "
                    f"{s.title} resolves names by their case here (C2)",
                    hint=f"write the name as {folded[name.lower()]}",
                    construct="NAME RESOLUTION",
                    sql=_shown(node),
                )


def _resolve_tables(tree: Any, schemas: Mapping[str, Any]) -> None:
    """Point each table the query reads at the input it names, as DuckDB
    resolves names (#706): `shop.main.orders`, `main.orders` and `orders` are
    one table where the inputs' keys say so, and the same table name in two
    schemas stays two inputs. The table keeps its name as its alias, so the
    query's own column references still resolve, and carries the `INPUT`
    mark."""
    by_full: dict[tuple[str, str, str], str] = {}
    for key in schemas:
        full = full_name(key)
        if full in by_full:
            raise Unsupported(
                f"the inputs {by_full[full]!r} and {key!r} are the same table in "
                f"{_current().title} ({'.'.join(full)}); declare it once",
                construct="FROM",
            )
        by_full[full] = key

    def table(node: sge.Table) -> None:
        qualified = bool(node.args.get("db") or node.args.get("catalog"))
        key = by_full.get(full_name(node))
        if key is None and qualified:
            raise SqlUnsupported(
                f"FROM {_shown(node)}: only the inputs' tables can be read",
                hint="add the table to the tables, under its qualified name "
                f"(for example '{node.sql(_current().read)}'), as {_current().title} resolves it",
                construct="FROM",
            )
        if key is None:
            return
        node.meta[INPUT] = True
        # `qualify` parses the name of a table without an alias (SG-20).
        if not qualified and key == node.name and sge.SAFE_IDENTIFIER_RE.match(key):
            return
        alias = node.args.get("alias") or sge.TableAlias(this=sge.to_identifier(node.name))
        node.set("catalog", None)
        node.set("db", None)
        node.set("this", sge.to_identifier(key, quoted=True))
        node.set("alias", alias)

    for node in list(tables_read(tree)):
        table(node)


def names_read(
    tree: sge.Expr, normalized: Callable[[str], str] = _normalized
) -> Iterator[tuple[sge.Table, sge.CTE | None]]:
    """The tables and CTEs `tree` reads, each time it names one, in the order of the text:
    the name, and the CTE it is, or None for a table. A CTE's body sees the CTEs before it,
    as `_Lift.query` scopes them (#2166), and under `WITH RECURSIVE` itself;
    a CTE's name read in its own body otherwise is the table (#4351, L49).
    `normalized` folds a name as the dialect resolves it."""
    Scope = dict[str, sge.CTE]

    def walk(node: sge.Expr, scope: Scope) -> Iterator[tuple[sge.Table, sge.CTE | None]]:
        with_ = node.args.get("with_")
        if with_ is not None:
            for cte in with_.expressions:
                inner = {**scope, normalized(cte.alias): cte}
                yield from walk(cte.this, inner if with_.args.get("recursive") else scope)
                scope = inner
        if isinstance(node, sge.Table) and isinstance(node.this, sge.Identifier):
            qualified = node.args.get("db") or node.args.get("catalog")
            yield node, None if qualified else scope.get(normalized(node.name))
        for key, value in list(node.args.items()):
            if key == "with_":
                continue
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, sge.Expr):
                    yield from walk(child, scope)

    yield from walk(tree, {})


def tables_read(
    tree: sge.Expr, normalized: Callable[[str], str] = _normalized
) -> Iterator[sge.Table]:
    """The tables `tree` reads, each time it names one: not a name of a CTE in scope
    (`names_read`)."""
    return (table for table, cte in names_read(tree, normalized) if cte is None)


def _check_aliases(s: Surface, tree: Any, schemas: Mapping[str, Any]) -> None:
    """Refuse a name in WHERE, GROUP BY or HAVING that the engine and
    SQLGlot's `qualify` read differently. `qualify` reads an output alias
    there; the engines read an input column first (`select a + 1 as a …
    having a = 42`), and in WHERE a name some input of a join has is that
    input's even where an alias renames it (`l.a AS a … WHERE a`: ambiguous).
    A WHERE that reads no alias (`Surface.where_aliases`) raises on one. The
    input columns are those of the SELECT's own FROM, so a column of another
    input, or of the context sverify supplies, is no clash (#4351, L58)."""
    every = {_normalized(c) for t in schemas.values() for c in t.names}
    inputs = {id(t) for t in tables_read(tree)}
    ctes: dict[str, list[sge.CTE]] = {}
    for cte in tree.find_all(sge.CTE):
        ctes.setdefault(_normalized(cte.alias), []).append(cte)

    def named(query: sge.Expr) -> set[str] | None:
        names = query.named_selects if isinstance(query, sge.Query) else ["*"]
        return None if "*" in names else {_normalized(n) for n in names}

    def source(node: sge.Expr) -> set[str] | None:
        """A source's columns, or None where they are not known here."""
        if isinstance(node, sge.Table) and isinstance(node.this, sge.Identifier):
            if id(node) in inputs:
                schema = schemas.get(node.name)
                return None if schema is None else {_normalized(c) for c in schema.names}
            found = ctes.get(_normalized(node.name), [])
            return named(found[0].this) if len(found) == 1 else None
        if isinstance(node, sge.Subquery):
            return named(node.this)
        return None

    def visible(sel: sge.Select) -> set[str]:
        out: set[str] = set()
        for node in from_items(sel):
            names = source(node)
            if names is None:
                return every
            out |= names
        return out

    for sel in tree.find_all(sge.Select):
        bare = {_normalized(e.name) for e in sel.expressions if _unqualified(e)}
        renamed = {
            _normalized(e.alias): e.this
            for e in sel.expressions
            if isinstance(e, sge.Alias) and _normalized(e.alias) not in bare
        }
        if not renamed:
            continue
        columns = visible(sel)
        for clause in ("where", "group", "having"):
            node = sel.args.get(clause)
            if node is None:
                continue
            for col in node.find_all(sge.Column):
                name = _normalized(col.name)
                if col.table or name not in renamed:
                    continue
                item = renamed[name]
                same = isinstance(item, sge.Column) and _normalized(item.name) == name
                if name in columns and not same:
                    raise Unsupported(
                        f"{name} in {clause.upper()} is both an input column and an output "
                        "alias, which SQLGlot and DuckDB resolve differently; rename the alias",
                        construct=clause.upper(),
                    )
                if clause != "where":
                    continue
                if same and _inputs_with(sel, name, schemas) > 1:
                    raise Unsupported(
                        f"{name} in WHERE names an input column, which more than one of "
                        "the join's inputs has: the engine raises on the ambiguity; write it "
                        "qualified",
                        hint=f"qualify it, as {_shown(item)}",
                        construct="WHERE",
                    )
                if not same and not s.where_aliases:
                    raise Unsupported(
                        f"{name} in WHERE is an output alias, which {s.title} SQL does not "
                        "read in WHERE",
                        hint="write the aliased expression in the WHERE",
                        construct="WHERE",
                    )


def _inputs_with(sel: sge.Select, name: str, schemas: Mapping[str, Any]) -> int:
    """How many of the inputs `sel` reads may have a column `name`: a table
    by its schema, and any other input (a subquery, a CTE) as if it has."""
    count = 0
    for node in from_items(sel):
        schema = schemas.get(node.name) if isinstance(node, sge.Table) else None
        if schema is None or name in {_normalized(c) for c in schema.names}:
            count += 1
    return count


def _unqualified(e: sge.Expression) -> bool:
    """Is the select item `e` a bare column, `a` or `a AS a`?"""
    col = e.this if isinstance(e, sge.Alias) else e
    return (
        isinstance(col, sge.Column)
        and not col.table
        and _normalized(col.name) == _normalized(e.alias_or_name)
    )


#: The constructs (`_function`) of the functions whose value differs between
#: runs, so no proof covers their result: the clock's, and the random ones.
_NONDETERMINISTIC = CLOCKS | {
    f"function {name}" for name in ("rand", "random", "uuid", "gen_random_uuid", "setseed")
}


#: SQLGlot's classes of those functions; a name it does not know is an `Anonymous`.
_NONDETERMINISTIC_FUNCS = tuple(f for f in sge.ALL_FUNCTIONS if _function(f()) in _NONDETERMINISTIC)


def _nondeterministic(node: sge.Func) -> SqlUnsupported:
    return SqlUnsupported(
        f"{_shown(node)} gives another value on every run, so no proof covers its result",
        hint="pass the value in as a column or a constant",
        construct=_function(node),
        sql=_shown(node),
    )


def _unread_call(s: Surface, f: sge.Anonymous) -> SqlUnsupported | None:
    """The refusal of a call SQLGlot does not know, if the lift refuses it."""
    name = f.name.lower()
    if _function(f) in _NONDETERMINISTIC:
        return _nondeterministic(f)
    if name in _UNREAD_AGGREGATES:
        return SqlUnsupported(
            f"{name}() is not supported yet: {_UNREAD_AGGREGATES[name]} (#326)",
            hint="write the step in Ibis, or compute it from other aggregates",
            issue=326,
            construct=f"function {name}",
            sql=_shown(f),
        )
    if name not in s.known:
        return SqlUnsupported(
            f"unknown function {f.name}(): {s.title} SQL here has no such function",
            hint=f"check the name against {s.title}'s functions, or write the step in Ibis",
            construct=f"function {name}",
            sql=_shown(f),
        )
    return None


def _check_rejected(s: Surface, tree: Any, schemas: Mapping[str, Any]) -> None:
    """Refuse text that `qualify` would read and that the engines reject, or
    read otherwise than each other (#4667):

    - a WITH that defines a name twice (DuckDB's Duplicate CTE name, Spark's
      DUPLICATED_CTE_NAMES);
    - an integer ORDER BY key that names no output column, such as `ORDER BY
      0` (DuckDB's ORDER term out of range, Spark's ORDER_BY_POS_OUT_OF_RANGE);
    - a table alias's column list that names fewer columns than the table
      has, where the dialect needs all (`Surface.alias_names_every_column`)."""
    for with_ in tree.find_all(sge.With):
        names = [_normalized(c.alias) for c in with_.expressions]
        twice = next((n for n in names if names.count(n) > 1), None)
        if twice is not None:
            raise SqlUnsupported(
                f"the WITH defines {twice} twice, which the engines reject",
                hint="give each CTE its own name",
                construct="WITH",
            )
    for order in tree.find_all(sge.Order):
        query = order.parent
        if not isinstance(query, sge.Select):
            continue
        n = len(query.expressions)
        # An UNNEST of a struct, a star or COLUMNS gives more columns than it is written as.
        expands = query.is_star or any(
            e.find(sge.Unnest, sge.Star, sge.Columns, sge.Explode) for e in query.expressions
        )
        for o in order.expressions:
            key = o.this
            lit = key.this if isinstance(key, sge.Neg) else key
            if not (isinstance(lit, sge.Literal) and not lit.is_string and lit.this.isdigit()):
                continue
            pos = -int(lit.this) if isinstance(key, sge.Neg) else int(lit.this)
            if pos < 1 or (pos > n and not expands):
                raise SqlUnsupported(
                    f"ORDER BY {pos} names no output column, which the engines reject",
                    hint="order by a column, or by its position in the select list",
                    construct="ORDER BY",
                )
    if s.alias_names_every_column:
        for t in tree.find_all(sge.Table):
            alias = t.args.get("alias")
            given = alias.columns if alias is not None else []
            schema = schemas.get(t.name) if t.meta.get(INPUT) else None
            if given and schema is not None and len(given) != len(schema.names):
                raise SqlUnsupported(
                    f"FROM {_shown(t)} names {len(given)} of the table's "
                    f"{len(schema.names)} columns, which {s.title} rejects",
                    hint="name every column, or none",
                    construct="FROM",
                )


def _check_export_state(tree: Any, query: str) -> None:
    """DuckDB's `agg(x) EXPORT_STATE` gives the aggregate's state, which
    SQLGlot reads as the alias `EXPORT_STATE` of the aggregate's value
    (docs/upstream/bugs/SG-9.json): refused. `agg(x) AS export_state` is an
    ordinary alias; the tree doesn't keep the AS, the tokens do (#4351)."""

    def bare() -> bool:
        from sqlglot.tokens import TokenType

        tokens = _tokens(query) or []
        return any(
            a.token_type == TokenType.R_PAREN and b.text.upper() == "EXPORT_STATE"
            for a, b in itertools.pairwise(tokens)
        )

    for a in tree.find_all(sge.Alias):
        name = a.args.get("alias")
        if (
            isinstance(name, sge.Identifier)
            and not name.quoted
            and name.name.upper() == "EXPORT_STATE"
            and bare()
        ):
            raise Unsupported(
                f"{_shown(a)}: EXPORT_STATE is not supported (SG-9); drop it to read the "
                "aggregate's value",
                construct="EXPORT STATE",
            )


#: The comparisons and predicates whose operands SQLGlot may have bound
#: tighter than the dialect does (SG-14), and the predicates of those whose
#: text ends at a closing word or parenthesis (`x IS NULL`, `x IN (…)`), so
#: that nothing after them can join their last operand.
_COMPARISONS = (
    sge.EQ, sge.NEQ, sge.LT, sge.LTE, sge.GT, sge.GTE, sge.NullSafeEQ, sge.NullSafeNEQ,
    sge.Like, sge.ILike, sge.SimilarTo, sge.RegexpLike, sge.Glob, sge.In, sge.Between,
)  # fmt: skip
_CLOSED = (sge.Is, sge.In)


#: The text of a negated predicate, `b IS NOT NULL` or `b NOT IN (…)`, which
#: SQLGlot writes as `NOT` of the predicate, as it does a prefix `NOT b IS NULL`.
_NEGATED = re.compile(
    r"\bIS\s+NOT\b|\bNOTNULL\b|\bNOT\s+(IN|BETWEEN|LIKE|ILIKE|RLIKE|REGEXP|GLOB|SIMILAR)\b",
    re.IGNORECASE,
)


def _prefix_not(query: str, node: sge.Not) -> bool:
    """Whether `node` is a prefix `NOT b IS NULL`, which SQLGlot's tree cannot
    tell from `b IS NOT NULL`: the query writes no negated predicate
    (`_NEGATED`), or the text before the operand's first value ends in the
    keyword `NOT`. False where neither shows, such as a first value with no
    position in `query` (`NULL`, `true`)."""
    if not _NEGATED.search(query):
        return True
    leaf: Any = node.this
    while isinstance(leaf, sge.Expression) and "start" not in leaf.meta:
        leaf = leaf.this
    if not isinstance(leaf, sge.Expression):
        return False
    return re.search(r"\bNOT[\s(]*$", query[: leaf.meta["start"]], re.IGNORECASE) is not None


def _right_of_comparison(node: sge.Expr, query: str) -> bool:
    """Whether the text of `node` starts inside the right operand of an
    enclosing comparison: SQLGlot binds `<` tighter than `=` and `<>`, so
    `d <> c IS NULL < c` is `d <> ((c IS NULL) < c)` to it, and the `d <>`
    takes `c` first in DuckDB's reading, `((d <> c) IS NULL) < c`. Walks up
    through the left operands that start where `node` does, and stops at a
    prefix `NOT`, which nothing to its left reaches into (`_prefix_not`)."""
    while isinstance(node.parent, (*_COMPARISONS, sge.Not)):
        if isinstance(node.parent, sge.Not) and _prefix_not(query, node.parent):
            return False
        if node.arg_key == "expression" and not isinstance(node.parent, sge.Not):
            return True
        if node.arg_key != "this":
            return False
        node = node.parent
    return False


def _check_predicate_precedence(s: Surface, tree: Any, query: str) -> None:
    """Refuse a predicate the dialect binds looser than a comparison
    (`Surface.loose`), written without parentheses as the comparison's
    operand: SQLGlot reads `a = b IS NULL` as `a = (b IS NULL)` and
    `a IS DISTINCT FROM b = c` as `(a IS DISTINCT FROM b) = c`, where DuckDB
    and Spark read `(a = b) IS NULL` and `a IS DISTINCT FROM (b = c)`
    (docs/upstream/bugs/SG-14.json). Parentheses are `Paren` nodes to SQLGlot, so
    a parenthesised operand reads as written. A left operand that ends the
    text it covers (`a IS NULL = c`) reads the same both ways, and is kept,
    unless a comparison to its left could take its first value
    (`d <> c IS NULL < c`, `_right_of_comparison`);
    so are a prefix `NOT` (`a < NOT b IS NULL`, `NOT` of `b IS NULL` to
    both), the values of `IN (…)` and the bounds of `BETWEEN`."""
    for node in tree.find_all(*_COMPARISONS):
        keys = ("this",) if isinstance(node, sge.In | sge.Between) else ("this", "expression")
        for key in keys:
            child = node.args.get(key)
            if isinstance(child, sge.Not) and _prefix_not(query, child):
                continue
            inner = child.this if isinstance(child, sge.Not) else child
            if type(inner).__name__ not in s.loose:
                continue
            if (
                key == "this"
                and isinstance(inner, _CLOSED)
                and not _right_of_comparison(node, query)
            ):
                continue
            raise SqlUnsupported(
                f"{_shown(node)} without parentheses: SQLGlot binds {_keywords(inner)} "
                f"tighter than the operator beside it, where {s.title} binds it looser (SG-14)",
                hint="write the operand that is meant in parentheses: (a = b) IS NULL, or "
                "a = (b IS NULL)",
                construct=_keywords(inner),
                sql=_shown(node),
            )
    # `NOT b IS NULL || s` is `(NOT b IS NULL) || s` to SQLGlot, and `NOT (b IS NULL || s)`
    # to the engines, as `NOT` binds looser than all but AND and OR (SG-21, #6929).
    for node in tree.find_all(sge.Binary):
        if isinstance(node.this, sge.Not) and not isinstance(node, sge.Connector | sge.Predicate):
            raise SqlUnsupported(
                f"{_shown(node)}: SQLGlot takes the NOT with its first operand alone, where "
                f"{s.title} takes it with all of it",
                hint="write (NOT b IS NULL) || 'x' to join the text to the NOT",
                construct="NOT",
                sql=_shown(node),
            )


def _check_using(s: Surface, tree: Any, schemas: Mapping[str, Any]) -> None:
    """Refuse what `qualify` reads otherwise than the engines in a SELECT
    with a USING or NATURAL join, before it rewrites the join.

    - A star `qualify` expands to other columns (SG-15): `t.*` leaves the
      key columns out of the right table's, and `*` over a further join
      drops that join's columns of an earlier key's name, where DuckDB and
      Spark keep both. A `*` over a chain the engines and `qualify` read
      alike still lifts (`_star_chain_kept`).
    - A key the join's left side holds twice (#3206): after
      `a JOIN b USING (k)`, `JOIN c USING (x)` could join on `a.x` or
      `b.x`. DuckDB and Spark refuse it, and `qualify` picks one. A source
      whose columns aren't known here (a function, a set operation) leaves
      its SELECT's keys unchecked.
    - A USING, NATURAL, RIGHT or FULL join after a comma (#4351, L4 and
      L5). The engines join it to the sources after the comma alone
      (`a, (b RIGHT JOIN c …)`), and the lift and `qualify` to all before it.
      An inner, LEFT, SEMI or ANTI join with ON gives the same rows either
      way."""
    ctes = {c.alias_or_name.lower(): c for c in tree.find_all(sge.CTE)}

    def source(node: Any, seen: frozenset[str]) -> list[str] | None:
        alias = node.args.get("alias")
        named = [c.name for c in alias.columns] if alias is not None and alias.columns else None
        if isinstance(node, sge.Table) and not node.args.get("db"):
            key = node.name.lower()
            cte = ctes.get(key)
            if cte is not None and key not in seen:
                own = [c.name for c in cte.args["alias"].columns]
                return named or own or output(cte.this, seen | {key})
        if isinstance(node, sge.Table):
            schema = schemas.get(node.name)
            return named or (list(schema) if schema is not None else None)
        if isinstance(node, sge.Subquery):
            return named or output(node.this, seen)
        return None

    def output(body: Any, seen: frozenset[str]) -> list[str] | None:
        if not isinstance(body, sge.Select):
            return None
        joined = columns(body, seen)
        if joined is None:
            return None
        out: list[str] = []
        for e in body.expressions:
            if isinstance(e, sge.Star):
                out += [n for n, _ in joined]
            elif isinstance(e, sge.Column) and isinstance(e.this, sge.Star):
                out += [n for n, t in joined if t == e.table]
            else:
                out.append(e.alias_or_name)
        # DuckDB renames a derived table's repeated names (`x`, `x_1`) and
        # Spark keeps both: left to `qualify`.
        return out if len({n.lower() for n in out}) == len(out) else None

    def columns(select: Any, seen: frozenset[str]) -> list[tuple[str, str]] | None:
        """The (column, source) pairs of the SELECT's FROM and joins, each
        USING key once, refusing an ambiguous key."""
        first = select.args.get("from_")
        if first is None:
            return []
        cols = source(first.this, seen)
        if cols is None:
            return None
        out = [(c, first.this.alias_or_name) for c in cols]
        for j in select.args.get("joins") or []:
            right = source(j.this, seen)
            if right is None:
                return None
            using = j.args.get("using")
            natural = (j.method or "").upper() == "NATURAL"
            left = out
            low = [n.lower() for n, _ in left]
            if s.case_sensitive and (using or natural):
                _check_key_case(s, j, [n for n, _ in left], right)
            keys = (
                [c.name for c in using]
                if using
                else [n for n in dict.fromkeys(low) if n in {r.lower() for r in right}]
                if natural
                else []
            )
            for k in keys:
                held = [t for n, t in left if n.lower() == k.lower()]
                if len(held) > 1:
                    shown = _shown(j.this)
                    join = f"NATURAL JOIN {shown}" if natural else f"JOIN {shown} USING ({k})"
                    raise SqlUnsupported(
                        f"{join}: {k} is a column of both "
                        f"{' and '.join(held)} before this join, so it is ambiguous",
                        hint=f"write the join with ON and name the table: ON {held[0]}.{k} = "
                        f"{j.this.alias_or_name}.{k}",
                        construct="JOIN USING",
                        sql=_shown(j),
                    )
            if (j.kind or "").upper() in ("SEMI", "ANTI"):
                continue
            merged = {k.lower() for k in keys}
            out += [(c, j.this.alias_or_name) for c in right if c.lower() not in merged]
        return out

    for node in tree.find_all(sge.Select):
        joins = node.args.get("joins") or []
        comma = False
        for j in joins:
            if comma and (
                j.args.get("using")
                or (j.method or "").upper() == "NATURAL"
                or (j.side or "").upper() in ("RIGHT", "FULL")
            ):
                raise SqlUnsupported(
                    f"{_shown(j)} after a comma join is not supported yet",
                    hint="write the comma join as CROSS JOIN and put the later join in "
                    "parentheses, or write it with ON",
                    construct="JOIN",
                    sql=_shown(j),
                )
            comma = comma or not (
                j.args.get("using") or j.args.get("on") or j.method or j.side or j.kind
            )
        if not any(j.args.get("using") or (j.method or "").upper() == "NATURAL" for j in joins):
            continue
        for e in node.expressions:
            qualified = isinstance(e, sge.Column) and isinstance(e.this, sge.Star) and e.table
            if qualified or (isinstance(e, sge.Star) and not _star_chain_kept(joins)):
                raise Unsupported(
                    f"{e.sql()} with JOIN … USING or NATURAL JOIN is not supported yet "
                    "(SG-15); list the columns",
                    construct="JOIN USING",
                )
        columns(node, frozenset())


def _check_key_case(s: Surface, j: sge.Join, left: list[str], right: list[str]) -> None:
    """Refuse a USING or NATURAL join whose key the two sides spell in
    different cases: the engine finds no common column (a NATURAL join is
    then a cross join), and SQLGlot joins on the two (#4351, L44)."""
    using = j.args.get("using")
    if using:
        bad = [c.name for c in using if c.name not in left or c.name not in right]
    else:
        folded = {n.lower() for n in left}
        bad = [n for n in right if n not in left and n.lower() in folded]
    if bad:
        raise SqlUnsupported(
            f"{_shown(j)}: {bad[0]} is not a column of both sides in this case, and "
            f"{s.title} resolves names by their case here (C2)",
            hint="write the join with ON, each column in its table's case",
            construct="JOIN USING",
            sql=_shown(j),
        )


def _star_chain_kept(joins: list[Any]) -> bool:
    """Whether `qualify` expands `*` over these joins to the engines' columns:
    one join; joins that are all NATURAL; or USING joins where each names
    none of the earlier joins' keys, or all of them (`USING (k)` then
    `USING (k, x)`). A later join on some of the earlier keys only, or an ON
    or CROSS join after USING or NATURAL, makes `qualify` drop columns."""
    if len(joins) <= 1 or all(j.method.upper() == "NATURAL" for j in joins):
        return True
    keys: set[str] = set()
    for j in joins:
        using = j.args.get("using")
        if not using or j.method.upper() == "NATURAL":
            return False
        names = {c.name.lower() for c in using}
        if keys & names and not keys <= names:
            return False
        keys |= names
    return True


def _mark_written(tree: sge.Expr) -> bool:
    """Note what `qualify` rewrites, in one walk: the names written with a table
    (`note_qualified`) and the query's own COALESCEs. And write `FROM t, UNNEST(l)
    AS u` as `AS u(u)`: DuckDB names the column after the bare alias, and binds
    `u` to it, where SQLGlot's `qualify` reads the alias as a table only.

    Returns:
        Whether a SELECT is inside another, so that a name may be of an outer table.
    """
    selects = 0
    for node in list(tree.find_all(sge.Column, sge.Coalesce, sge.Unnest, sge.Select)):
        if isinstance(node, sge.Column):
            note_qualified(node)
        elif isinstance(node, sge.Coalesce):
            node.meta[_WRITTEN] = True
        elif isinstance(node, sge.Select):
            selects += 1
        elif isinstance(node.parent, sge.From | sge.Join):
            alias = node.args.get("alias")
            if isinstance(alias, sge.TableAlias) and alias.name and not alias.columns:
                alias.set("columns", [alias.this.copy()])
    return selects > 1
