"""The SQL dialect as the lift reads it (`sverify.sql_lift`): the profiles
(`Profile`, `PORTABLE`, `DUCKDB`), the dialect's `Surface` and the `reading`
block that makes it current, and the helpers that read and show its text: the
names of nodes and functions, the context column, and name normalization."""

from __future__ import annotations

import contextlib
import contextvars
import dataclasses
import functools
import re
import types
from collections.abc import Callable, Iterator, Mapping, MutableSet, Sequence
from typing import Any

import ibis
import sqlglot as sg
import sqlglot.expressions as sge
from sqlglot.optimizer.normalize_identifiers import normalize_identifiers
from sqlglot.schema import MappingSchema
from sqlglot.tokens import TokenType

from sverify import _functions
from sverify.plan_json import SqlUnsupported

#: DuckDB's functions SQLGlot parses as `Anonymous`, which the lift reads
#: (`sverify_duckdb.sql.DUCKDB_SQL.known`; the areas add theirs).
_KNOWN = {"date_part", "datepart", "prefix", "suffix"}


#: What a refusal says where a constant is needed (#176).
CONSTANT_FIX = "use a literal, or write each case with CASE WHEN"

#: The suffix of the construct an aggregate read over a window is offered to
#: `Surface.values` as: its class name and this (`Sum OVER`), where a GROUP BY
#: offers the class name alone (ruling 481 N1).
OVER = " OVER"


#: The (group, option) of Lean's option table each `Profile` field reads.
_OPTIONS = {
    "overflow": ("int.arith", "overflow"),
    "on_division_by_zero": ("int.div", "on_division_by_zero"),
    "min_mod_neg_one": ("int.mod", "min_mod_neg_one"),
    "float_division_by_zero": ("fp.div", "on_division_by_zero"),
    "domain_error": ("fp.elem", "on_domain_error"),
    "log_zero": ("fp.log", "on_log_zero"),
    "corr_degenerate": ("agg.stat", "stat_degenerate"),
}


def _reference(field: str) -> str:
    """The portable profile's behaviour at `field`'s option: its default where a plan
    may ask for another (`substrait-check --options`, through the snapshot)."""
    c = _functions.choice("reference", *_OPTIONS[field])
    (behaviour,) = c.default or c.behaviours
    return behaviour


@dataclasses.dataclass(frozen=True)
class Profile:
    """What a dialect's functions do, as data the lift reads (#231: "keep it
    simple"). The Lean side is `Profile.reference` (`core/Sverify/Core/Profile.lean`)
    and `Profile.duckdb` (`engines/duckdb/Sverify/DuckDB/Profile.lean`). How the
    text reads is the dialect's `Surface`, the same under each of its profiles.

    Attributes:
        name: `"duckdb"` or `"portable"`, as `sv.sql`'s `semantics`.
        overflow: Integer `+ - *`, negation, `//` and `sum` that leave the
            declared width: `"ERROR"` (DuckDB, and #185's reference default).
        on_division_by_zero: `//` and `%` by zero: `"ERROR"` (DuckDB with
            `error_on_division_by_zero`, its default, and the portable semantics).
        min_mod_neg_one: `MIN % -1` of integers: `"ERROR"` (DuckDB raises,
            `duckdb-R15-int-modulus`) or `"ZERO"` (reference: the remainder,
            0, fits).
        float_division_by_zero: `/` by zero, which divides doubles:
            `"ERROR"` (reference). DuckDB's `/` is the generated lift's.
        domain_error: Elementary functions and `power` outside their domain
            (`sqrt(-1)`, `power(-8, 1/3)`): `"NAN"` (DuckDB) or `"ERROR"`
            (reference, #257).
        log_zero: A logarithm of 0: `"MINUS_INFINITY"` (DuckDB) or `"ERROR"`
            (reference).
        corr_degenerate: `CORR` of one pair or of a side whose values are
            all equal: `"NAN"` (DuckDB, `duckdb-corr`) or `"NULL"`
            (reference, `corrOf`). Of no pairs it is NULL in both.
    """

    name: str
    overflow: str = _reference("overflow")
    on_division_by_zero: str = _reference("on_division_by_zero")
    min_mod_neg_one: str = _reference("min_mod_neg_one")
    float_division_by_zero: str = _reference("float_division_by_zero")
    domain_error: str = _reference("domain_error")
    log_zero: str = _reference("log_zero")
    corr_degenerate: str = _reference("corr_degenerate")


#: The reference's choices: `Profile`'s defaults.
PORTABLE = Profile("portable")
#: DuckDB's own value where its table leaves several: its facts
#: (`test_duckdbs_log_of_zero_is_its_fact`). `MIN % -1` raises at 2.0.0 and
#: gives 0 at 2.0.1 (`duckdb-int-modulus-min-neg-one`), and the table holds
#: at both; the lift reads it as 2.0.0's error.
_DUCKDB_OPEN = {
    "log_zero": "MINUS_INFINITY",
    "corr_degenerate": "NAN",
    "min_mod_neg_one": "ERROR",
}


def _duckdb(field: str) -> str:
    """DuckDB's behaviour at `field`'s option: its table's one value
    (`Profile.duckdb`, through the snapshot), or its fact where the table
    leaves several. Its `/` by zero keeps the portable profile's: D76 asks for a
    nonzero divisor."""
    if field == "float_division_by_zero":
        return _reference(field)
    c = _functions.choice("duckdb", *_OPTIONS[field])
    values = c.default or c.behaviours
    if field in _DUCKDB_OPEN:
        behaviour = _DUCKDB_OPEN[field]
        assert len(values) > 1 and behaviour in values, (field, c)
        return behaviour
    (behaviour,) = values
    return behaviour


#: DuckDB's choices, read from its table.
DUCKDB = Profile("duckdb", **{f: _duckdb(f) for f in _OPTIONS})


#: The `IS` predicates (`IS [NOT] NULL`, `IS [NOT] TRUE`, `ISNULL`, `IS [NOT]
#: DISTINCT FROM`, …) by SQLGlot node class: looser than a comparison in
#: DuckDB and Spark, as in SQL, and tighter in SQLGlot (SG-14).
IS_PREDICATES = frozenset({"Is", "NullSafeEQ", "NullSafeNEQ"})


@dataclasses.dataclass(frozen=True, eq=False)
class Surface:
    """A SQL dialect as the lift reads its text (#866): what is the same under
    each of its profiles. A dialect's front end passes its surface to `lift`,
    and the lift reads every dialect fact from it, never a dialect's name.

    Attributes:
        read: SQLGlot's name of the dialect, which parses, tokenizes and
            qualifies the text and writes it back in messages.
        title: The dialect's name in messages: `"DuckDB"`.
        native: The profile of the dialect's own semantics, what its engine
            computes; the other is `PORTABLE`, the portable semantics.
        null_ordering: Where NULLs sort when a key doesn't say, as SQLGlot's
            `NULL_ORDERING` names it (DuckDB: `"nulls_are_last"`, in both
            directions, F2), checked against SQLGlot's dialect on every lift.
        types: Ibis's type mapper of the dialect, which writes the inputs'
            column types for `qualify`.
        catalog: The catalog of a table name that has none.
        db: The schema of a table name that has none.
        generated: The generated lift table's semantics (`substrait-check
            --lift-table`) by `semantics` name: the table's entries are proved
            for this dialect only (DuckDB's: `{"duckdb": "duckdb", "portable":
            "duckdb-portable"}`). A dialect without one refuses every construct the
            table lifts, naming `issue`.
        checks: Run on the text and its tokens before parsing: each refuses
            (`Unsupported`) a construct SQLGlot's tree cannot tell from another.
        rewrites: Run on the parsed tree before the areas' `PARSE_REWRITES`.
        known: The functions SQLGlot parses as `Anonymous` that the lift
            reads; the areas add theirs when they are imported.
        rules: The constructs the dialect reads, by SQLGlot node class, each
            with the engine fact that shows what the engine computes for it
            (ruling 288, H1); any other node of the query is refused, naming
            `issue`. None reads every construct the lift has a rule for
            (DuckDB's, whose evidence is the DuckDB replay).
        syntax: The node classes that carry no meaning of their own (names,
            aliases, parentheses, the clauses that hold the others), read
            beside `rules`.
        values: Whether the dialect's lift reads a construct, a SQLGlot node
            class, at a signature: the Ibis types of the operands it reads and
            of its result. An aggregate over a window comes as its class name
            followed by `OVER`. None reads every one.
        coerces: Whether the dialect converts a value of the first Ibis type
            to the second where the text does not say so (C4: each such
            coercion rests on a fact); None converts as the lift's rules do.
        orders: Whether the dialect's facts state the order of an Ibis type,
            which `<`, `>`, `min`, `max` and a sort key read; None orders
            every type the lift's rules do.
        case_sensitive: Whether the engine resolves names by their exact
            case (Spark's profile sets `spark.sql.caseSensitive`). SQLGlot
            resolves them case-insensitively, so a name that matches an
            input or an alias only in another case is refused (C2).
        where_aliases: Whether WHERE reads the SELECT's output aliases where
            no input column has the name (DuckDB's does). Spark's and T-SQL's
            WHERE reads the inputs only, and raises on an alias: False refuses
            an alias in WHERE.
        every_column_hides: Whether a column of any type hides an outer table of its
            name in a subquery, so that `t.id` raises where the column has no fields, as in
            Spark (spark-alias-hidden-by-column). DuckDB reads the outer table there.
        range_offset_widens: Whether a RANGE frame's integer offset that the
            ORDER BY key's type cannot hold widens the bound's arithmetic to
            the offset's own type, as DuckDB types the literal: INTEGER,
            BIGINT or HUGEINT (duckdb-range-offset-widens). Otherwise such an
            offset is refused: Spark raises casting it to the key's type
            (spark-range-offset-cast). An integer offset over a date is read
            only where this holds.
        full_key_of_all: Whether the key of USING joins with a FULL one among
            them is the COALESCE of every joined source's column, as DuckDB
            types it (duckdb-using-key-type). Otherwise it is that of the
            sources the key is read from up to the FULL join
            (spark-using-key-type).
        alias_names_every_column: Whether a table alias's column list
            must name every column of the table, as Spark's does
            (ASSIGNMENT_ARITY_MISMATCH, #4667). DuckDB's renames the first
            columns and keeps the others' names (#3773).
        loose: The predicates, by SQLGlot node class, that the dialect binds
            looser than a comparison and SQLGlot tighter: `a = b IS NULL` is
            `(a = b) IS NULL` to DuckDB and `a = (b IS NULL)` to SQLGlot
            (docs/upstream/bugs/SG-14.json). Written unparenthesised beside a
            comparison, one is refused (`_check_predicate_precedence`).
        decimal_measure: The type of `sum` or `avg` (the first argument) of a
            `DECIMAL(p, s)`, as `(precision, scale)` of `(p, s)`, or None for a
            `DOUBLE`. DuckDB's `sum` is `(38, s)` and its `avg` a `DOUBLE`;
            Spark's are the portable profile's, `(min(38, p + 10), s)` and
            `(min(38, p + 4), s + 4)` (`_decimals.sum_digits`, `Measure.sumDigits`;
            `_decimals.avg_digits`). Either way the plan's `sum` raises past
            `min(38, p + 10)` digits.
        partial_sums: The type a dialect's `sum` or `avg` of a value of the
            given type accumulates at, where a partial sum past it raises in
            an order of the rows the engine chooses, with the fact that says
            so; or None where none does (Spark's: spark-sum-int,
            spark-sum-decimal; ruling 400). The lift adds two measures beside
            the aggregate's own: the sums of the positive and of the negative
            values at that type, which raise exactly where some order's
            partial sum does (`_partial_sums`), and lists them in
            `Lifted.partial_sums`, by which a report names their issue.
        context: The Ibis types of the context's columns, `now` and `today`
            (D80), where the dialect's engine fact gives `CURRENT_TIMESTAMP`
            and `CURRENT_DATE` one value per statement or query (DuckDB's,
            Spark's): the lift reads them from the one-row input
            `sverify_context`, and `rules` need not name them. None refuses
            them. A `now` of a type the front-end doesn't read is `binary`, an
            opaque column (D67): a SELECT may give it as an output, and every
            other use is refused (`parse._join_context`, ruling 632).
        zone_exit: What a refusal of a timestamp beside one with a time zone says
            to write instead, where the dialect has no `x AT TIME ZONE 'UTC'`;
            None names that.
        translations: The dialect's own rules, by SQLGlot node class, read in
            place of the shared rule of that class: each writes the core
            expression equal to the engine's value, with a fact behind it
            (F370 C1 and K1: T-SQL's string `=` is `rtrim(a, ' ') = rtrim(b, ' ')`).
            A translation may call the shared rule (`RULES`) where it doesn't
            change the meaning.
        joins_strings: What stands between two strings that the dialect reads as
            one, where an engine fact says so (DuckDB's: duckdb-adjacent-strings).
            Other strings side by side are refused; None refuses them all.
        issue: The issue a refusal of a construct the dialect doesn't read yet
            names (#3499 for Spark's lift, #3016 for T-SQL's). None, the default,
            for DuckDB's, where such a refusal is DuckDB's own: it raises on a
            string it cannot read.
    """

    read: str
    title: str
    native: Profile
    null_ordering: str
    types: Any
    catalog: str
    db: str
    generated: Mapping[str, str] = dataclasses.field(default_factory=dict)
    checks: tuple[Callable[[str, Sequence[Any]], None], ...] = ()
    rewrites: tuple[Callable[[sge.Expr], sge.Expr], ...] = ()
    known: MutableSet[str] = dataclasses.field(default_factory=set)
    rules: Mapping[str, str] | None = None
    syntax: frozenset[str] = frozenset()
    values: Callable[[str, Sequence[Any], Any], bool] | None = None
    coerces: Callable[[Any, Any], bool] | None = None
    orders: Callable[[Any], bool] | None = None
    case_sensitive: bool = False
    where_aliases: bool = True
    every_column_hides: bool = False
    range_offset_widens: bool = False
    full_key_of_all: bool = False
    alias_names_every_column: bool = False
    loose: frozenset[str] = IS_PREDICATES
    decimal_measure: Callable[[str, tuple[int, int]], tuple[int, int] | None] = lambda name, d: (
        (38, d[1]) if name == "sum" else None
    )
    partial_sums: Callable[[str, Any], tuple[Any, str] | None] = lambda name, t: None
    context: Mapping[str, Any] | None = None
    zone_exit: str | None = None
    translations: Mapping[type, Callable[..., Any]] = dataclasses.field(default_factory=dict)
    joins_strings: re.Pattern[str] | None = None
    issue: int | None = None

    @property
    def profiles(self) -> dict[str, Profile]:
        """The profiles by `semantics` name: the dialect's own and the portable semantics."""
        return {self.native.name: self.native, PORTABLE.name: PORTABLE}

    def profile(self, semantics: str) -> Profile:
        """The profile `semantics` names.

        Raises:
            ValueError: It names none of the dialect's.
        """
        found = self.profiles.get(semantics)
        if found is None:
            raise ValueError(
                f"semantics must be one of {', '.join(self.profiles)}, not {semantics!r}"
            )
        return found


_SURFACE: contextvars.ContextVar[Surface | None] = contextvars.ContextVar(
    "sverify_sql_surface", default=None
)

#: The mark on a USING key's `COALESCE`: the positions of the arguments that
#: give its type (`parse._own_keys`), which the lift reads where the types differ.
USING_KEY = "sverify_using_key"

#: The tables `parse` resolves names against, for the dialect's rewrites and
#: the parse rewrites that need a table's or column's name as declared
#: (`relations._unpivot`, #4076; Spark's `_check_spark_rejects`, #4667).
PARSE_SCHEMAS: contextvars.ContextVar[Mapping[str, Any] | None] = contextvars.ContextVar(
    "sverify_sql_parse_schemas", default=None
)


def parse_schemas() -> Mapping[str, Any]:
    """The schemas `parse` was given (Ibis schemas by table name), read only,
    or `{}` outside a parse. A dialect's `Surface.rewrites` read them to tell
    an input table or column from a name the query defines (#4667)."""
    return types.MappingProxyType(dict(PARSE_SCHEMAS.get() or {}))


def _current() -> Surface:
    """The surface of the lift running (`reading`): the helpers that read the
    text (`_shown`, `_normalized`, `full_name`) read it from here, as
    `plan_json`'s builders read the plan being compiled.

    Raises:
        RuntimeError: No `reading` block is open.
    """
    found = _SURFACE.get()
    if found is None:
        raise RuntimeError("the SQL is read outside `sverify.sql_lift.reading`")
    return found


def _zone_exit(utc: str) -> str:
    """How a refusal of a timestamp beside one with a time zone ends: `utc`, which
    names `x AT TIME ZONE 'UTC'`, or what the dialect has (`Surface.zone_exit`)."""
    return f"{_current().zone_exit or utc} (#1725)"


@contextlib.contextmanager
def reading(s: Surface) -> Iterator[Surface]:
    """Lift with `s` as the surface the text is read with, inside the block."""
    token = _SURFACE.set(s)
    try:
        yield s
    finally:
        _SURFACE.reset(token)


def _function(node: Any) -> str:
    """A refusal's `construct` for a function: `function` and sqlglot's name for it,
    or the name a call SQLGlot does not know was written with, lower-cased."""
    if isinstance(node, sge.Anonymous | sge.AnonymousAggFunc):
        return f"function {node.name.lower()}"
    name = node.sql_name() if isinstance(node, sge.Func) else node.key
    return f"function {name.lower()}"


def _category(node: Any) -> str:
    """A node's `construct`, for a refusal and for a dialect difference: its
    function (`function corr`), else its kind in upper case (`CAST`)."""
    return _function(node) if isinstance(node, sge.Func) else _keywords(node)


#: SQL keywords for the sqlglot classes whose words do not read off the class name.
_KEYWORDS = {
    "NullSafeEQ": "IS NOT DISTINCT FROM",
    "NullSafeNEQ": "IS DISTINCT FROM",
    "Neg": "NEGATION",
    "Intersect": "INTERSECT",
    "Union": "UNION",
}


def _keywords(node: Any) -> str:
    """The SQL keywords of a node that is no function: sqlglot's class name split
    into words (`AlterTable` is `ALTER TABLE`, `GTE` stays `GTE`), where
    `_KEYWORDS` has no spelling."""
    name = type(node).__name__
    words = re.findall(r"[A-Z][A-Z0-9]*(?![a-z])|[A-Z][a-z0-9]*", name)
    return _KEYWORDS.get(name) or " ".join(words).upper()


#: The single tokens `to_table` reads as a table though they are no name.
_NO_NAME = {TokenType.STRING, TokenType.NUMBER, TokenType.PARAMETER, TokenType.PLACEHOLDER}


def full_name(table: sge.Table | str) -> tuple[str, str, str]:
    """A table's (catalog, schema, name) as the dialect being read resolves
    it: the defaults are its `catalog` and `db` (DuckDB's `memory` and
    `main`), and the names are normalized."""
    s = _current()
    if isinstance(table, str):
        return _full_name_of(table, s)
    parts = (table.catalog or s.catalog, table.db or s.db, table.name)
    c, d, n = (_normalized(p) for p in parts)
    return c, d, n


@functools.lru_cache(maxsize=1024)
def _full_name_of(table: str, s: Surface) -> tuple[str, str, str]:
    """`full_name` of a table named by text, an input's key, while `s` is
    read: parsed once per key and surface, where it was parsed in every lift."""
    return full_name(keyed_table(table, s.read))


def keyed_table(key: str, dialect: str) -> sge.Table:
    """The table an input's key names: a path of names as SQL writes it
    (`shop."my orders"`), or the names between the dots of any other text, such as
    `$t` or `shop.my orders`. SQLGlot reads `$t` as the table `t` (SG-20, #6359)."""
    try:
        tokens = sg.tokenize(key, read=dialect)
    except sg.errors.TokenError:
        tokens = []
    if (
        len(tokens) % 2 == 1
        # The tokens are the whole key: no blank, comment or `;` is left out.
        and sum(t.end - t.start + 1 for t in tokens) == len(key)
        and all((t.token_type == TokenType.DOT) == (i % 2 == 1) for i, t in enumerate(tokens))
        and not any(t.token_type in _NO_NAME for t in tokens)
    ):
        return sge.to_table(key, dialect=dialect)
    names = key.split(".")
    if len(names) > 3 or not all(names):
        names = [key]
    return sge.table_(*reversed(names), quoted=True)


#: The one-row input that holds the run's environment values (D80). Its name
#: has no dot: the checker's written plan reads a dotted name as a qualified one.
CONTEXT = "sverify_context"


def context_schema(columns: Mapping[str, Any]) -> ibis.Schema:
    """The context's schema from its columns' types, each non-null: a run binds
    every column to a value, and the engines' facts give one value per query
    (ruling 391, M5)."""
    return ibis.schema({c: ibis.dtype(t).copy(nullable=False) for c, t in columns.items()})


#: The words of the functions the context stands for (`context_column`), in
#: DuckDB's and Spark's SQL: a query without them reads no context.
CONTEXT_WORDS = re.compile(r"\b(now|today|curdate|current_timestamp|current_date)\b", re.IGNORECASE)


def context_column(node: sge.Expr) -> str | None:
    """The context column `node` reads: `CURRENT_TIMESTAMP` and `now()` read
    `now`, `CURRENT_DATE` and `today()` `today` (ruling 386, K1). A precision
    (`CURRENT_TIMESTAMP(3)`) or another spelling reads none."""
    # SQLGlot reads DuckDB's `today()` as `CurrentDate`, like `CURRENT_DATE`,
    # and `now()` as an `Anonymous` call; `CURRENT_TIMESTAMP(3)` keeps its
    # precision in `args`.
    if isinstance(node, sge.CurrentTimestamp | sge.CurrentDate) and not node.args:
        return "now" if isinstance(node, sge.CurrentTimestamp) else "today"
    if isinstance(node, sge.Anonymous) and node.name.lower() == "now" and not node.expressions:
        return "now"
    return None


def _from_context(node: sge.Expr) -> sge.Expr:
    """A context function as a scalar subquery of the context, which reads
    its one row wherever the function stands: in a filter, an aggregate's
    select list or a subquery alike. It is `max` of the column, an aggregate
    without groups, which the checker knows has one row; the context's one
    row makes it the value (`LIMIT 1` would leave the row open). An opaque
    column has no `max`: `parse._join_context` reads it from a cross join."""
    col = context_column(node)
    if col is None:
        return node
    read = sge.select(sge.Max(this=sge.column(col))).from_(sge.table_(CONTEXT))
    sub = sge.Subquery(this=read)
    sub.meta[CONTEXT] = node  # what a message shows (`_sql`)
    return sub


def transform_up(tree: sge.Expr, fun: Callable[[sge.Expr], sge.Expr]) -> sge.Expr:
    """`tree` with `fun` applied to each node, its children before it, in place.
    SQLGlot's `transform` skips the subtree of a node it replaced, so a
    rewrite nested in a rewritten node stayed as written (#4351, L59, L60:
    a nested simple CASE, a nested COALESCE); here `fun` sees each node's
    children rewritten already."""
    for node in reversed(list(tree.walk(bfs=False))):
        new = fun(node)
        if new is not node:
            if node is tree:
                tree = new
            else:
                node.replace(new)
    return tree


def _as_written(node: sge.Expr) -> sge.Expr:
    """A context read as the function the query wrote (`_from_context`)."""
    return node.meta.get(CONTEXT, node) if isinstance(node, sge.Subquery) else node


def _sql(node: sge.Expr) -> str:
    """`node` written in the dialect being read, for a message, with each
    context read as the function the query wrote: a node inside one, too."""
    up: sge.Expr | None = node
    while up is not None:
        if isinstance(up, sge.Subquery) and CONTEXT in up.meta:
            return up.meta[CONTEXT].sql(_current().read)
        up = up.parent
    if any(isinstance(n, sge.Subquery) and CONTEXT in n.meta for n in node.walk()):
        node = node.transform(_as_written)
    return node.sql(_current().read)


#: The key of a call's `meta` that holds the function's name as the query writes it.
_SPELLED = "spelled"


def note_spelling(tree: sge.Expr, query: str) -> None:
    """Note the name each function in `tree`, parsed from `query`, has there: SQLGlot
    writes some under another one (`TO_VARCHAR` as `TO_CHAR`), which a user doesn't find in
    their SQL."""
    for node in tree.find_all(sge.Func):
        start, end = node.meta.get("start"), node.meta.get("end")
        if start is not None and end is not None:
            name = query[start : end + 1]
            if name.isidentifier():
                node.meta[_SPELLED] = name.upper()


def _spelled(node: sge.Expr, text: str) -> str:
    """`text`, the SQL of `node`, with each function named as the query names it, where
    every call of that name in `text` has one spelling."""
    names: dict[str, set[str]] = {}
    for f in node.find_all(sge.Func):
        if not isinstance(f, sge.Anonymous | sge.AnonymousAggFunc) and _SPELLED in f.meta:
            head = re.match(r"\w+(?=\()", f.sql(_current().read))
            if head:
                names.setdefault(head[0], set()).add(f.meta[_SPELLED])
    for name, spelled in names.items():
        if len(spelled) == 1 and (new := next(iter(spelled))) != name:
            text = re.sub(rf"\b{name}\(", f"{new}(", text)
    return text


def _shown(node: sge.Expr) -> str:
    if isinstance(node, sge.Is) and isinstance(node.expression, sge.Boolean):
        # SQLGlot leaves the predicate out in a dialect without it.
        text = f"{_sql(node.this)} IS {'TRUE' if node.expression.this else 'FALSE'}"
    elif isinstance(node, sge.JSONExtract) and node.meta.get("start") is None:
        text = f"{_sql(node.this)}:{node.expression.sql(_current().read).strip(chr(39))}"
    else:
        text = _spelled(node, _sql(node))
    return text if len(text) <= 60 else text[:57] + "..."


def _normalized(name: str) -> str:
    """A table or column name as `qualify` normalizes it in the dialect being
    read: DuckDB's names are case-insensitive."""
    return _normalized_in(name, _current().read)


@functools.cache
def _normalized_in(name: str, dialect: str) -> str:
    """`_normalized`, once per name and dialect: a scan reads every column's."""
    return normalize_identifiers(sge.to_identifier(name), dialect=dialect).name


def named_schema(tables: Mapping[str, Mapping[str, str]], dialect: str) -> MappingSchema:
    """The SQL types of the columns of `tables`, as SQLGlot resolves a query's names
    with. SQLGlot parses each name of a schema given as a dict, and reads `$id`, `@id`
    and `"id"` as `id` (SG-20, #6359), so the names are normalized here, unparsed."""
    return MappingSchema(
        {
            _normalized_in(table, dialect): {
                _normalized_in(column, dialect): t for column, t in columns.items()
            }
            for table, columns in tables.items()
        },
        dialect=dialect,
        normalize=False,
    )


def traced(column: str, query: Any, types: Mapping[str, Mapping[str, str]], dialect: str) -> Any:
    """SQLGlot's lineage of the output `column` of `query`, over tables with columns of
    these `types`, each name unparsed as in `named_schema`."""
    from sqlglot.lineage import lineage

    name: Any = sge.to_identifier(column)
    return lineage(name, query, schema=named_schema(types, dialect), dialect=dialect)


def leaf_column(node: Any) -> str:
    """The table's column that a leaf of `traced` reads, whose name is SQL: `z."$id"`."""
    return sge.to_column(node.name).name


#: An interval unit as (months, microseconds) per unit.
_INTERVAL_UNITS = {
    "microsecond": (0, 1),
    "millisecond": (0, 1_000),
    "second": (0, 1_000_000),
    "minute": (0, 60_000_000),
    "hour": (0, 3_600_000_000),
    "day": (0, 86_400_000_000),
    "week": (0, 7 * 86_400_000_000),
    "month": (1, 0),
    "quarter": (3, 0),
    "year": (12, 0),
}


def interval_terms(node: sge.Interval) -> list[tuple[int, str]]:
    """A constant interval's terms, each an integer and a unit of
    `_INTERVAL_UNITS`: `INTERVAL '1 month 2 days'` is `[(1, "month"), (2, "day")]`."""
    unit, value = node.args.get("unit"), node.this
    text = value.this if isinstance(value, sge.Literal) else None
    if isinstance(unit, sge.Var) and text is not None:
        text = f"{text} {unit.name}"
    pairs = re.findall(r"(-?\d+)\s*([a-z]+)", (text or "").lower())
    rest = re.sub(r"(-?\d+)\s*([a-z]+)", "", (text or "").lower()).strip()
    units = [u.removesuffix("s") for _, u in pairs]
    if not pairs or rest or any(u not in _INTERVAL_UNITS for u in units):
        raise SqlUnsupported(
            f"{_shown(node)} is not supported yet; an interval is integers, each with a "
            f"unit ({', '.join(_INTERVAL_UNITS)})",
            construct="INTERVAL",
        )
    return [(int(n), u) for (n, _), u in zip(pairs, units, strict=True)]
