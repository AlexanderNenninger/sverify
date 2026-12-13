"""The lift's shared parts (`sverify.sql_lift`): profiles, the generated lift
table, parsing, the `_Lift` class, which lifts the relations (reads, joins,
set operations, aggregates, windows, sorts, limits), the helpers the areas
share, and `RULES`, the rule of each expression node, which each area's module
fills with `register`."""

from __future__ import annotations

import contextlib
import contextvars
import copy
import dataclasses
import datetime as dt_
import functools
import re
from collections.abc import Callable, Iterator, Mapping, MutableSet, Sequence
from decimal import Decimal, localcontext
from typing import Any, cast

import ibis
import ibis.expr.datatypes as dt
import sqlglot as sg
import sqlglot.expressions as sge
from sqlglot.errors import ErrorLevel
from sqlglot.optimizer.normalize_identifiers import normalize_identifiers
from sqlglot.optimizer.qualify import qualify

from sverify import _decimals, _decorrelation, _functions
from sverify._dialect import DialectDifference, difference
from sverify._unsupported import CLOCKS, QUANTILE_OF_DECIMAL
from sverify._user_text import did_you_mean
from sverify.plan_json import (
    Json,
    SqlUnsupported,
    Unsupported,
    anchor,
    call,
    cast_json,
    column_of,
    compiling,
    decimal_literal,
    distinct_rel,
    emit_rel,
    field_ref,
    if_then,
    literal,
    plan,
    project_rel,
    read_rel,
    select,
    type_json,
    values_rel,
)
from sverify.plan_json import decimal_dtype as _decimal
from sverify.plan_json import same_type as _same

__all__ = ["DUCKDB", "PORTABLE", "Lifted", "Profile", "Surface", "lift", "parse", "reading"]

#: DuckDB's functions SQLGlot parses as `Anonymous`, which the lift reads
#: (`sverify_duckdb.sql.DUCKDB_SQL.known`; the areas add theirs).
_KNOWN = {"date_part", "datepart", "prefix", "suffix"}


# --------------------------------------------------------------------------
# Profiles

#: What a refusal says where a constant is needed (#176).
CONSTANT_FIX = "use a literal, or write each case with CASE WHEN"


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
    """The reference's behaviour at `field`'s option: its default where a plan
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
            `error_on_division_by_zero`, its default, and the reference).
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
    leaves several. Its `/` by zero keeps the reference's: D76 asks for a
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
            computes; the other is `PORTABLE`, the reference.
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
            "reference"}`). A dialect without one refuses every construct the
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
            of its result. None reads every one.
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
        loose: The predicates, by SQLGlot node class, that the dialect binds
            looser than a comparison and SQLGlot tighter: `a = b IS NULL` is
            `(a = b) IS NULL` to DuckDB and `a = (b IS NULL)` to SQLGlot
            (docs/upstream/bugs/SG-14.json). Written unparenthesised beside a
            comparison, one is refused (`_check_predicate_precedence`).
        decimal_measure: The type of `sum` or `avg` (the first argument) of a
            `DECIMAL(p, s)`, as `(precision, scale)` of `(p, s)`, or None for a
            `DOUBLE`. DuckDB's `sum` is `(38, s)` and its `avg` a `DOUBLE`;
            Spark's are the reference's, `(min(38, p + 10), s)` and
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
            them.
        translations: The dialect's own rules, by SQLGlot node class, read in
            place of the shared rule of that class: each writes the core
            expression equal to the engine's value, with a fact behind it
            (F370 C1 and K1: T-SQL's string `=` is `rtrim(a, ' ') = rtrim(b, ' ')`).
            A translation may call the shared rule (`RULES`) where it doesn't
            change the meaning.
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
    loose: frozenset[str] = IS_PREDICATES
    decimal_measure: Callable[[str, tuple[int, int]], tuple[int, int] | None] = lambda name, d: (
        (38, d[1]) if name == "sum" else None
    )
    partial_sums: Callable[[str, Any], tuple[Any, str] | None] = lambda name, t: None
    context: Mapping[str, Any] | None = None
    translations: Mapping[type, Callable[..., Any]] = dataclasses.field(default_factory=dict)
    issue: int | None = None

    @property
    def profiles(self) -> dict[str, Profile]:
        """The profiles by `semantics` name: the dialect's own and the reference."""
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

#: The tables `parse` resolves names against, for the parse rewrites that need
#: a column's name as its table declares it (`relations._unpivot`, #4076).
PARSE_SCHEMAS: contextvars.ContextVar[Mapping[str, Any] | None] = contextvars.ContextVar(
    "sverify_sql_parse_schemas", default=None
)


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


@contextlib.contextmanager
def reading(s: Surface) -> Iterator[Surface]:
    """Lift with `s` as the surface the text is read with, inside the block."""
    token = _SURFACE.set(s)
    try:
        yield s
    finally:
        _SURFACE.reset(token)


# --------------------------------------------------------------------------
# The generated lift (#268)
#
# With DuckDB's semantics, the constructs the generated lift table covers are
# lifted as the table says: Lean generates each entry and proves it means
# what DuckDB computes (`engines/duckdb/Sverify/DuckDB/Lift.lean`), NaN and ±inf
# included, and `substrait-check --lift-table` exports it. The rules below
# that say "pending generation" are still written by hand.


@dataclasses.dataclass(frozen=True)
class LiftTable:
    """`substrait-check --lift-table`: the generated lift, by semantics.

    Attributes:
        functions: The templates' function anchors: the functions' names.
        scalars: By the table's semantics (`"duckdb"`, `"reference"`, `"spark"`,
            `"spark-reference"`: `Surface.generated`), then by construct (`"DOUBLE / DOUBLE"`): the
            entry, with its `args` and `result` types and its `template` or
            why it is `refused`.
        aggregates: By the table's semantics, then by construct
            (`"avg(BIGINT)"`): its `measures` and the `finish` over them.
    """

    functions: Mapping[int, str]
    scalars: Mapping[str, Mapping[str, Json]]
    aggregates: Mapping[str, Mapping[str, Json]]


_LIFT_TABLE: list[LiftTable] = []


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


def lift_table() -> LiftTable:
    """The generated lift table, read from the checker once."""
    if not _LIFT_TABLE:
        import json
        import subprocess

        from sverify._checker import checker_path

        out = subprocess.run(
            [str(checker_path()), "--lift-table"], capture_output=True, text=True, check=True
        ).stdout
        raw = json.loads(out)
        scalars: dict[str, dict[str, Json]] = {}
        for e in raw["lift"]:
            scalars.setdefault(e["semantics"], {})[e["construct"]] = e
        aggregates: dict[str, dict[str, Json]] = {}
        for e in raw["aggregates"]:
            if e["aggregate"] is not None:
                aggregates.setdefault(e["semantics"], {})[e["construct"]] = e["aggregate"]
        _LIFT_TABLE.append(
            LiftTable(
                {f["anchor"]: f["name"].split(":")[0] for f in raw["functions"]},
                scalars,
                aggregates,
            )
        )
    return _LIFT_TABLE[0]


#: The table's types.
_TABLE_TYPES: dict[str, Any] = {
    "i8": dt.int8,
    "i64": dt.int64,
    "fp64": dt.float64,
    "boolean": dt.boolean,
}


def _instantiate(template: Any, args: Sequence[Json]) -> Any:
    """A template (or a part of one) with its field references `i` replaced
    by `args[i]`, and its functions anchored in the plan being built."""
    if isinstance(template, list):
        return [_instantiate(t, args) for t in template]
    if not isinstance(template, dict):
        return template
    if (i := column_of(template)) is not None:
        return copy.deepcopy(args[i])
    out: dict[str, Any] = {k: _instantiate(v, args) for k, v in template.items()}
    if "functionReference" in out:
        functions: Mapping[int, str] = lift_table().functions
        out["functionReference"] = anchor(functions[out["functionReference"]])
    return out


def _table_semantics(lf: _Lift) -> str:
    """The generated table's semantics of the lift's profile.

    Raises:
        Unsupported: The dialect has no generated lift table.
    """
    found = lf.surface.generated.get(lf.profile.name)
    if found is None:
        raise SqlUnsupported(
            f"{lf.surface.title} SQL reads this construct only through a generated lift, "
            "which it does not have yet",
            issue=lf.surface.issue,
            construct="GENERATED LIFT",
        )
    return found


def _generated(lf: _Lift, construct: str, args: Sequence[E]) -> E:
    """`construct` of `args` as the generated table lifts it under the lift's
    semantics (the arguments brought to its types first). Each entry is proved
    to mean the function under that semantics; under the reference's it also
    gives the dialect's value wherever it gives a value (D54,
    `liftReference_refines_duckdb`, #2008; `liftSparkReference_refines_spark`,
    #3120). Raises `Unsupported` where the table refuses it, and where the
    dialect has no generated table."""
    semantics = _table_semantics(lf)
    entry = lift_table().scalars[semantics].get(construct)
    if entry is None:
        raise SqlUnsupported(
            f"{lf.surface.title} SQL has no generated lift of {construct} yet",
            issue=lf.surface.issue,
            construct=f"function {construct.lower()}",
        )
    if "refused" in entry:
        raise SqlUnsupported(
            f"{construct}: {entry['refused']}", construct=f"function {construct.lower()}"
        )
    ts = [_TABLE_TYPES[a] for a in entry["args"]]
    js = [lf.to(a, t).json for a, t in zip(args, ts, strict=True)]
    # An argument the template names more than once, and evaluates on every
    # row, is bound to a column first (#1952).
    shared = _shareable(semantics, construct)
    js = [lf.share(j) if i in shared else j for i, j in enumerate(js)]
    return E(_instantiate(entry["template"], js), _TABLE_TYPES[entry["result"]])


@functools.cache
def _shareable(semantics: str, construct: str) -> frozenset[int]:
    """The arguments of `construct`'s template that it names more than once
    and evaluates on every row: those in its first condition or outside any
    `CASE`, and the first operand of an `and` or `or` (the second is
    evaluated only where the first does not decide)."""
    template = lift_table().scalars[semantics][construct]["template"]
    functions = lift_table().functions
    refs: list[int] = []

    def count(t: Any) -> None:
        if isinstance(t, list):
            for x in t:
                count(x)
        elif isinstance(t, dict):
            if (i := column_of(t)) is not None:
                refs.append(i)
            else:
                for v in t.values():
                    count(v)

    def always(t: Any) -> set[int]:
        if not isinstance(t, dict):
            return set()
        if (i := column_of(t)) is not None:
            return {i}
        if "ifThen" in t:
            return always(t["ifThen"]["ifs"][0]["if"])
        if "cast" in t:
            return always(t["cast"]["input"])
        if "scalarFunction" in t:
            f = t["scalarFunction"]
            args = [a["value"] for a in f["arguments"]]
            if functions[f["functionReference"]] in ("and", "or"):
                args = args[:1]
            return set().union(*(always(a) for a in args))
        return set()

    count(template)
    return frozenset(i for i in always(template) if refs.count(i) > 1)


def _is_call(j: Json) -> bool:
    """Whether `j` is a function call, or casts one."""
    while isinstance(j, dict) and "cast" in j:
        j = j["cast"]["input"]
    return isinstance(j, dict) and "scalarFunction" in j


def _fields(j: Any) -> set[int]:
    """The input columns an expression reads."""
    if isinstance(j, list):
        return set().union(*(_fields(x) for x in j))
    if not isinstance(j, dict):
        return set()
    sel = j.get("selection")
    if isinstance(sel, dict) and "rootReference" in sel:
        # A column, or a reference into one of its values.
        return {sel["directReference"]["structField"].get("field", 0)}
    return set().union(*(_fields(v) for v in j.values()))


def _with_shared(rel: Json, width: int, shared: list[Json]) -> Json:
    """`rel` with the bound arguments appended as columns `width`, `width +
    1`, …: each projection appends those that read no column of its own."""
    group: list[Json] = []
    for j in shared:
        if any(f >= width for f in _fields(j)):
            rel = {"project": {"input": rel, "expressions": group}}
            width, group = width + len(group), []
        group.append(j)
    return {"project": {"input": rel, "expressions": group}} if group else rel


@dataclasses.dataclass(frozen=True)
class Measures:
    """An aggregate as measures and the value computed from their columns.

    Attributes:
        parts: Each measure's function name, argument and output type.
        finish: The aggregate's value from the measures' columns.
    """

    parts: list[tuple[str, list[Json], Any]]
    finish: Callable[[list[Json]], E]


def _generated_agg(lf: _Lift, name: str, a: E) -> Measures | None:
    """DuckDB's `avg` of an integer (the exact sum and the count, divided as
    doubles), and its `sum` and `avg` of a double (a sum with no domain error
    and the extremes, #341), as the generated table lifts them, or None with
    the reference's semantics, whose rules are written by hand."""
    if lf.profile is not lf.surface.native:
        if lf.surface.generated and lf.profile.name not in lf.surface.generated:
            # The dialect's table states its own semantics only (Spark's): refused.
            _table_semantics(lf)
        return None
    if name == "avg" and a.type.is_integer():
        key, arg = "avg(BIGINT)", dt.int64
    elif name in ("sum", "avg") and a.type.is_floating():
        key, arg = f"{name}(DOUBLE)", dt.float64
    else:
        return None
    table = lift_table()
    agg = table.aggregates[_table_semantics(lf)][key]
    x = lf.to(a, arg).json
    parts = []
    for m in agg["measures"]:
        m = m["measure"]
        args = [_instantiate(v["value"], [x]) for v in m["arguments"]]
        out = _TABLE_TYPES[next(iter(m["outputType"]))]
        parts.append((table.functions[m["functionReference"]], args, out))
    names = [f for f, _, _ in parts]

    def finish(refs: list[Json]) -> E:
        value = _instantiate(agg["finish"], refs)
        if "count" not in names:
            return E(value, dt.float64)
        # A group whose values are all NULL has a count of 0 and a NULL sum,
        # so the quotient is NULL; the guard says so, for the check that
        # nothing divides by zero (#434).
        nonempty = call("gt", [refs[names.index("count")], literal(0, dt.int64)])
        return E(if_then([(nonempty, value)], literal(None, dt.float64)), dt.float64)

    return Measures(parts, finish)


# --------------------------------------------------------------------------
# Parsing and typing


@functools.lru_cache(maxsize=1024)
def _sql_type(s: Surface, dtype: Any) -> str:
    """The SQL type SQLGlot resolves an Ibis type's columns with in the
    dialect of `s`, once per type (it was a tenth of each lift's time)."""
    return s.types.from_ibis(dtype).sql(s.read)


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
                out += [query[last : tok.start], f"(SELECT * FROM {name})"]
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
    # The dialect's rewrites first: they settle what a node means (Spark's
    # `CAST` arrives as SQLGlot's `TryCast`), so the rules judge the tree as read.
    for rewrite in s.rewrites:
        tree = rewrite(tree)
    if s.rules is not None:
        _check_rules(s, tree)
    present = {type(n) for n in tree.walk()}
    token = PARSE_SCHEMAS.set(schemas)
    try:
        for rewrite, on in PARSE_REWRITES:
            if on is None or any(issubclass(t, on) for t in present):
                tree = rewrite(tree)
                present = {type(n) for n in tree.walk()}
    finally:
        PARSE_SCHEMAS.reset(token)
    if any(t.name.lower() == CONTEXT for t in tree.find_all(sge.Table)):
        raise SqlUnsupported(
            f"{CONTEXT} is the name of the input sverify supplies for CURRENT_TIMESTAMP "
            "and CURRENT_DATE",
            hint="give the table another name",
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
    _resolve_tables(tree, schemas)
    _check_aliases(tree, schemas)
    _check_using(tree, schemas)
    _check_set_precedence(tree)
    _check_predicate_precedence(s, tree, query)
    _check_export_state(tree)
    catalog: dict[str, object] = {
        name: {col: _sql_type(s, t) for col, t in schema.items()}
        for name, schema in schemas.items()
    }
    # `qualify` fails on a semi or anti join's USING key named without its table (SG-13),
    # after it rewrites the join: found first.
    semi = next(
        (
            j
            for j in tree.find_all(sge.Join)
            if (j.kind or "").upper() in ("SEMI", "ANTI") and j.args.get("using")
        ),
        None,
    )
    _keep_case(tree)
    _name_unnest_columns(tree)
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
    except ValueError as e:
        if semi is None:
            raise
        raise Unsupported(
            f"{semi.kind.upper()} JOIN … USING with its key unqualified is not supported yet; "
            "write it with ON a.k = b.k",
            construct="JOIN USING",
        ) from e
    if not isinstance(tree, sge.Select | sge.SetOperation):
        raise Unsupported(_ONLY_SELECT.format(type(tree).__name__), construct=_keywords(tree))
    _decorrelate(tree, catalog, s.read)
    return tree


def _decorrelate(tree: sge.Expression, catalog: Mapping[str, object], read: str) -> None:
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
        cols = catalog.get(src.name) if isinstance(src, sge.Table) else None
        if isinstance(cols, Mapping) and isinstance(t := cols.get(c.name), str):
            return sge.DataType.build(t, dialect=read)
        if not annotated:
            annotate_types(tree, schema=dict(catalog), dialect=read)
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
    elif isinstance(col := e.unalias(), sge.Column) and len(found := _find(col, scope)) == 1:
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
    """Refuse inputs whose names differ only in case, and a name that matches
    an input's table or column, a CTE or an alias only in another case: the
    engine resolves names by their exact case (`Surface.case_sensitive`),
    SQLGlot without it."""
    inputs = set(schemas) | {c for schema in schemas.values() for c in schema}
    seen: dict[str, str] = {}
    for name in sorted(inputs):
        if (other := seen.setdefault(name.lower(), name)) != name:
            raise Unsupported(
                f"the inputs' names {other} and {name} differ only in case, which SQLGlot "
                f"does not tell apart and {s.title} does here: rename one",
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


def full_name(table: sge.Table | str) -> tuple[str, str, str]:
    """A table's (catalog, schema, name) as the dialect being read resolves
    it: the defaults are its `catalog` and `db` (DuckDB's `memory` and
    `main`), and the names are normalized."""
    s = _current()
    if isinstance(table, str):
        table = sge.to_table(table, dialect=s.read)
    parts = (table.catalog or s.catalog, table.db or s.db, table.name)
    c, d, n = (_normalized(p) for p in parts)
    return c, d, n


def _resolve_tables(tree: Any, schemas: Mapping[str, Any]) -> None:
    """Point each table the query reads at the input it names, as DuckDB
    resolves names (#706): `shop.main.orders`, `main.orders` and `orders` are
    one table where the inputs' keys say so, and the same table name in two
    schemas stays two inputs. The table keeps its name as its alias, so the
    query's own column references still resolve."""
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
        if key is None or (not qualified and key == node.name):
            return
        alias = node.args.get("alias") or sge.TableAlias(this=sge.to_identifier(node.name))
        node.set("catalog", None)
        node.set("db", None)
        node.set("this", sge.to_identifier(key, quoted=True))
        node.set("alias", alias)

    def walk(node: sge.Expression, scope: frozenset[str]) -> None:
        # A CTE's body sees the CTEs before it, as `_Lift.query` scopes them (#2166).
        with_ = node.args.get("with_")
        if with_ is not None:
            inner = scope
            for cte in with_.expressions:
                walk(cte.this, inner)
                inner = inner | {_normalized(cte.alias)}
            scope = inner
        if isinstance(node, sge.Table) and isinstance(node.this, sge.Identifier):
            qualified = node.args.get("db") or node.args.get("catalog")
            if qualified or _normalized(node.name) not in scope:
                table(node)
        for key, value in list(node.args.items()):
            if key == "with_":
                continue
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, sge.Expression):
                    walk(child, scope)

    walk(tree, frozenset())


def _check_aliases(tree: Any, schemas: Mapping[str, Any]) -> None:
    """Refuse a name in WHERE, GROUP BY or HAVING that is both an output
    alias and an input column: DuckDB reads it as the column there, and
    SQLGlot's `qualify` as the alias (`select a + 1 as a … having a = 42`)."""
    columns = {_normalized(c) for s in schemas.values() for c in s.names}
    for sel in tree.find_all(sge.Select):
        aliases = {
            _normalized(e.alias)
            for e in sel.expressions
            if isinstance(e, sge.Alias)
            and not (isinstance(e.this, sge.Column) and e.this.name == e.alias)
        }
        for clause in ("where", "group", "having"):
            node = sel.args.get(clause)
            if node is None:
                continue
            for col in node.find_all(sge.Column):
                name = _normalized(col.name)
                if not col.table and name in aliases and name in columns:
                    raise Unsupported(
                        f"{name} in {clause.upper()} is both an input column and an output "
                        "alias, which SQLGlot and DuckDB resolve differently; rename the alias",
                        construct=clause.upper(),
                    )


# --------------------------------------------------------------------------
# Lifting


#: No Python value: the expression is not a constant.
_NO_VALUE = object()


#: The contexts where an integer literal takes a narrower integer operand's
#: type (`_Lift._integer_common`): the operators, and the functions that pick
#: one of their arguments. Each has a probe in `duckdb-coerce-int-literal-width`.
#: Comparisons, `IN` and `BETWEEN` compare exactly, so their type is not
#: observable.
_LITERAL_TYPED = frozenset(
    {
        "add", "subtract", "multiply", "//", "%", "CASE", "COALESCE", "greatest", "least",
        "nullif", "equal", "not_equal", "lt", "gt", "lte", "gte", "BETWEEN", "IN",
        "IS DISTINCT FROM",
    }
)  # fmt: skip


@dataclasses.dataclass
class E:
    """A lifted expression: its JSON, its type in the plan, and its value if
    it is a constant (which coercions write as a literal of the new type).

    `midnight`: DuckDB types it a TIMESTAMP, but it is always a date at
    midnight (`DATE + INTERVAL 1 DAY`, `date_trunc` of a DATE), so the plan
    holds the date. It compares, truncates and has date parts exactly as
    the timestamp; where a timestamp is needed (an output column) it is cast
    to one (`UnFn.dateTime`, #807).

    `literal`: an integer written in the query (with its sign), as DuckDB's
    binder types it: it takes the type of the other integer operand where it
    fits (`_Lift.common`). A constant folded from other operands is not one:
    `i8 + (50 + 50)` is an INTEGER (`duckdb-coerce-int-literal-width`).

    `whole_days`: an interval from columns that is a count of whole days
    (`n * INTERVAL 1 DAY`), so a DATE plus it is a date at midnight."""

    json: Json
    type: Any
    value: Any = _NO_VALUE
    midnight: bool = False
    literal: bool = False
    whole_days: bool = False

    @property
    def constant(self) -> bool:
        return self.value is not _NO_VALUE


def read_once(sub: Sub) -> Sub:
    """`sub`, reading each operand once: a dialect's translation
    (`Surface.translations`) that types its operands before it hands the node
    to the shared rule doesn't read them twice."""
    seen: dict[int, E] = {}

    def once(n: sge.Expression) -> E:
        if id(n) not in seen:
            seen[id(n)] = sub(n)
        return seen[id(n)]

    return once


class Bound(dict):
    """The expressions that are columns of the relation an expression is
    over: each grouping expression and measure of an aggregate (`grouped`:
    any other column is refused), and each window function."""

    def __init__(self, items: Any = (), grouped: bool = False) -> None:
        super().__init__(items)
        self.grouped = grouped


@dataclasses.dataclass
class Column:
    table: str | None
    name: str
    type: Any
    shown: str | None = None
    """The name as DuckDB shows it, where its case differs from `name`:
    names resolve without case, and an output column keeps the case of its
    definition (a table's column, an alias as written) (#3116)."""


@dataclasses.dataclass
class Lifted:
    """A lifted query: its plan (protobuf JSON) and its output schema."""

    plan: Json
    schema: ibis.Schema
    differences: tuple[DialectDifference, ...] = ()
    """Where the reference reads the text differently from DuckDB (`sverify._dialect`)."""
    context: Mapping[str, Any] | None = None
    """The Ibis types of `sverify_context`'s columns where the plan reads it
    (D80): the caller supplies that input, one row, bound once per run."""
    partial_sums: Mapping[str, tuple[tuple[str, str, str], ...]] = dataclasses.field(
        default_factory=dict
    )
    """The partial sums the plan states (`Surface.partial_sums`), by the width
    they raise past (`64 bits`, `38 digits`): the aggregate's name, the engine
    and the fact, by which a report names their issue (ruling 400)."""


#: Integer widths as DuckDB's decimals: `DECIMAL(p, 0)` holding each.
_INT_DIGITS = {8: 3, 16: 5, 32: 10, 64: 19}

#: Measures and the Substrait function each lifts to, from the aggregates'
#: table (`sverify._functions.AGGREGATES`). A dialect's own node joins it
#: (`blackbox.py`).
_AGGREGATES: dict[type, str] = {
    getattr(sge, node): a.name for a in _functions.AGGREGATES for node in a.lift
}

#: The aggregates that take their rows in the order of their ORDER BY,
#: which `_Lift.ordered` reads (#810).
_ORDERED = {a.name for a in _functions.AGGREGATES if a.ordered}

#: The aggregates that need every value of a group, which `_Lift.holistic`
#: reads (#53).
_HOLISTIC = {a.name for a in _functions.AGGREGATES if a.holistic}

#: The variance family's population measures; the others are a sample's.
_POPULATION = (sge.VariancePop, sge.StddevPop)

#: Aggregates of a pair of values.
_PAIRED = {a.name for a in _functions.AGGREGATES if a.paired}

#: Joins with a condition, by SQLGlot's (side, kind).
#: The arguments of a table or subquery in FROM that the lift reads.
_SOURCE_ARGS = {"this", "alias", "db", "catalog"}

_JOIN_TYPES = {
    ("", ""): "JOIN_TYPE_INNER",
    ("", "INNER"): "JOIN_TYPE_INNER",
    ("LEFT", ""): "JOIN_TYPE_LEFT",
    ("LEFT", "OUTER"): "JOIN_TYPE_LEFT",
    ("RIGHT", ""): "JOIN_TYPE_RIGHT",
    ("RIGHT", "OUTER"): "JOIN_TYPE_RIGHT",
    ("FULL", ""): "JOIN_TYPE_OUTER",
    ("FULL", "OUTER"): "JOIN_TYPE_OUTER",
    ("", "SEMI"): "JOIN_TYPE_LEFT_SEMI",
    ("LEFT", "SEMI"): "JOIN_TYPE_LEFT_SEMI",
    ("", "ANTI"): "JOIN_TYPE_LEFT_ANTI",
    ("LEFT", "ANTI"): "JOIN_TYPE_LEFT_ANTI",
}


def _find(col: sge.Column, scope: list[Column]) -> list[int]:
    """The columns of `scope` that `col` names."""
    return [
        i
        for i, c in enumerate(scope)
        if c.name == col.name and (not col.table or c.table == col.table)
    ]


def _resolved(node: sge.Expression, inner: list[Column], scope: list[Column]) -> sge.Expression:
    """`node` with each column renamed to the one it names, the inner query's
    first: `__inner.cJ` for `inner[J]`, else `__outer.cI` for `scope[I]`."""

    def rename(n: sge.Expression) -> sge.Expression:
        if not isinstance(n, sge.Column):
            return n
        if found := _find(n, inner):
            side, i = "__inner", found[0]
        elif found := _find(n, scope):
            side, i = "__outer", found[0]
        else:
            return n
        return sge.column(f"c{i}", table=side)

    return node.transform(rename)


def _and(parts: list[sge.Expression]) -> sge.Expression:
    """The conjunction of `parts`."""
    out = parts[0]
    for c in parts[1:]:
        out = sge.And(this=out, expression=c)
    return out


def _conjuncts(node: sge.Expression) -> list[sge.Expression]:
    """The top-level conjuncts of a condition, through parentheses."""
    if isinstance(node, sge.Paren):
        return _conjuncts(node.this)
    if isinstance(node, sge.And):
        return _conjuncts(node.this) + _conjuncts(node.expression)
    return [node]


#: The arguments of a SELECT the lift reads; any other one set is refused.
#: The expressions that evaluate every operand on every row they are evaluated
#: on, through which `_Lift.share` may bind an argument below the SELECT list.
_STRICT = frozenset(
    {
        sge.Add,
        sge.Sub,
        sge.Mul,
        sge.Div,
        sge.IntDiv,
        sge.Mod,
        sge.Pow,
        sge.Neg,
        sge.Paren,
        sge.Cast,
        sge.TryCast,
        sge.Column,
        sge.Literal,
        sge.Alias,
        # The operand and the lower bound are evaluated on every row; `_between`
        # keeps the upper bound out of what is bound.
        sge.Between,
    }
)

_SELECT_ARGS = {
    "with_",
    "expressions",
    "from_",
    "joins",
    "where",
    "group",
    "having",
    "order",
    "limit",
    "offset",
    "distinct",
}

#: The clauses of the queries SQLGlot reads that the subset lacks, by name.
#: The SELECT clauses the lift refuses, each with its rewrite or issue.
_CLAUSES = {
    "qualify": ("QUALIFY", "filter the window's column in a subquery (#319)"),
    "laterals": ("LATERAL", "write it as a join (#813)"),
    "pivots": ("PIVOT", "write one aggregate per value, SUM(CASE WHEN k = v THEN x END)"),
    "sample": ("SAMPLE", "sample the input before sverify reads it"),
}

_ONLY_SELECT = "{} is not supported; only SELECT queries are: write it as a SELECT"


def _option(name: str, value: str) -> Json:
    return {"name": name, "preference": [value]}


def _partial_sums(lf: _Lift, a: E, acc: Any, invocation: str) -> list[Json]:
    """The sums of `a`'s positive and of its negative values at `acc`
    (`Surface.partial_sums`, ruling 400 R2-R3). Every partial sum an engine
    forms, in any order and over any partitioning, is the sum of a sublist, so
    it lies between the two, and the order that adds the positive values first
    reaches each: no order's partial sum leaves `acc` exactly where both fit
    it. Each raises past `acc` as the reference's `SUM` does, where some order
    of the engine's raises, and adds nothing to the aggregate's value."""
    zero = literal(Decimal(0) if a.type.is_decimal() else 0, a.type)
    value = cast_json(a.json, acc)
    out = []
    for cmp in ("gt", "lt"):
        part = if_then([(fn(cmp, [a.json, zero], dt.boolean), value)], literal(None, acc))
        out.append(
            {
                "functionReference": anchor("sum"),
                "arguments": [{"value": part}],
                "outputType": type_json(acc),
                "options": _overflow(lf, acc),
                "invocation": invocation,
            }
        )
    return out


def fn(name: str, args: list[Json], out: Any, options: Sequence[Json] = ()) -> Json:
    """A call of `name` with its output type and options written out."""
    c = call(name, args)
    c["scalarFunction"]["outputType"] = type_json(out)
    if options:
        c["scalarFunction"]["options"] = list(options)
    return c


def _digits(t: Any) -> tuple[int, int]:
    """`(precision, scale)` of a decimal or an integer, as DuckDB widens it."""
    if t.is_decimal():
        return t.precision, t.scale
    return _INT_DIGITS[t.nbytes * 8], 0


def _numeric(t: Any) -> bool:
    return t.is_integer() or t.is_float64() or t.is_decimal()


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
    row makes it the value (`LIMIT 1` would leave the row open)."""
    col = context_column(node)
    if col is None:
        return node
    read = sge.select(sge.Max(this=sge.column(col))).from_(sge.table_(CONTEXT))
    sub = sge.Subquery(this=read)
    sub.meta[CONTEXT] = node  # what a message shows (`_sql`)
    return sub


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


def _shown(node: sge.Expr) -> str:
    text = _sql(node)
    return text if len(text) <= 60 else text[:57] + "..."


class _Lift:
    """Lifts one query with one profile of one surface, inside one `compiling`
    and one `reading` block."""

    def __init__(self, s: Surface, profile: Profile, schemas: Mapping[str, Any]):
        self.surface = s
        self.profile = profile
        # The inputs by their normalized names, as `qualify` writes them.
        self.schemas = {_normalized(n): (n, s) for n, s in schemas.items()}
        # The CTEs in scope, by name, each with the CTEs its body sees (the
        # ones defined before it), and the scopes of the queries a subquery
        # is in (which it may not read: no correlated subqueries).
        self.ctes: dict[str, tuple[sge.Expression, dict]] = {}
        self.outer: list[list[Column]] = []
        # The partial sums the plan states, by width (`Lifted.partial_sums`).
        self.partial_sums: dict[str, dict[tuple[str, str, str], None]] = {}
        # The overflow guard of each window whose RANGE frame bounds DuckDB
        # computes in its integer key's type (`_bound_guard`).
        self.guards: dict[int, Json] = {}
        # Where the reference reads this text differently from DuckDB (D54).
        self.differences: list[DialectDifference] = []
        # The arguments bound to columns below the SELECT list being lifted
        # (`share`), the first at column `shared_base`; None where nothing
        # may be bound.
        self.shared: list[Json] | None = None
        self.shared_base = 0

    def share(self, j: Json, *, calls: bool = False) -> Json:
        """`j` as a column computed below the SELECT list being lifted, where
        every row evaluates it anyway, or `j` itself. A template that names an
        argument several times then copies a column, and a nested expression
        stays linear in its depth (#1952). A column stays itself, and so
        does a constant: it reads no column, and the parser reads some only
        in place (a cast of a string literal). With `calls`, a function call
        of constants is bound too, where its value is not read in place (the
        operand of a `BETWEEN`, #2338)."""
        computed = calls and _is_call(j)
        if self.shared is None or column_of(j) is not None or not (_fields(j) or computed):
            return j
        self.shared.append(j)
        return field_ref(self.shared_base + len(self.shared) - 1)

    # -- relations ---------------------------------------------------------

    def query(self, node: sge.Expression) -> tuple[Json, list[Column]]:
        """A query's relation and its output columns."""
        if isinstance(node, sge.Subquery):
            return self.query(node.this)
        if not isinstance(node, sge.Select | sge.SetOperation):
            raise Unsupported(_ONLY_SELECT.format(type(node).__name__), construct=_keywords(node))
        if (with_ := node.args.get("with_")) is not None:
            # CTEs are inlined where they are read; each sees the ones before.
            # A WITH in front of a set operation covers all its branches.
            if with_.args.get("recursive"):
                raise Unsupported(
                    "WITH RECURSIVE is not supported yet (#320)",
                    issue=320,
                    construct="WITH RECURSIVE",
                )
            saved = self.ctes
            self.ctes = dict(saved)
            for cte in with_.expressions:
                self.ctes[_normalized(cte.alias)] = (cte.this, dict(self.ctes))
            body = node.copy()
            body.set("with_", None)
            try:
                return self.query(body)
            finally:
                self.ctes = saved
        if isinstance(node, sge.SetOperation):
            return self.set_op(node)
        for arg, (what, exit_) in _CLAUSES.items():
            if node.args.get(arg):
                raise SqlUnsupported(f"{what} is not supported yet; {exit_}", construct=f"{what}")
        extra = [k for k, v in node.args.items() if v and k not in _SELECT_ARGS]
        if extra:
            raise SqlUnsupported(
                f"SELECT with {', '.join(sorted(extra))} is not supported", construct="SELECT"
            )
        distinct = node.args.get("distinct")
        if distinct is not None and distinct.args.get("on") is not None:
            raise Unsupported(
                "DISTINCT ON is not supported; keep the rows whose "
                "ROW_NUMBER() OVER (PARTITION BY … ORDER BY …) is 1, in a subquery",
                construct="DISTINCT ON",
            )
        rel, scope = self.from_(node)
        shown = [_shown_name(e, scope) for e in node.expressions]
        if (where := node.args.get("where")) is not None:
            rel = self.filtered(rel, scope, where.this)

        group = node.args.get("group")
        parts = [*node.expressions, node.args.get("having"), node.args.get("order")]
        aggs = _aggregates(parts)
        groupings = _groupings(node, parts)
        bound: Bound = Bound()
        if group is not None or aggs:
            rel, scope, bound = self.aggregate(rel, scope, group, aggs, groupings, node.expressions)
            if (having := node.args.get("having")) is not None:
                cond = self.condition(having.this, scope, bound)
                rel = {"filter": {"input": rel, "condition": cond}}
        elif node.args.get("having") is not None:
            raise SqlUnsupported(
                "HAVING without GROUP BY or an aggregate",
                hint="add a GROUP BY, or an aggregate to the SELECT",
                construct="HAVING",
            )
        if wins := _windows([*node.expressions, node.args.get("order")]):
            rel, scope, bound = self.windows(rel, scope, bound, wins)
        if explodes := _explodes(node.expressions):
            if group is not None or aggs or wins:
                raise SqlUnsupported(
                    "UNNEST next to an aggregate or a window is not supported yet",
                    construct="UNNEST",
                )
            rel, scope, bound = self.unnest(rel, scope, bound, explodes)

        saved = self.shared, self.shared_base
        self.shared, self.shared_base = [], len(scope)
        try:
            outs = [self.expr(e.unalias(), scope, bound) for e in node.expressions]
            shared = self.shared
            if distinct is not None:
                for e in outs:
                    self.keyed(e.type, distinct)
        finally:
            self.shared, self.shared_base = saved
        rel = _with_shared(rel, len(scope), shared)
        names = [e.alias_or_name for e in node.expressions]
        outs = [self.timestamp_of(e) if e.midnight else e for e in outs]
        # Sort keys that are not output columns are computed after them, and
        # dropped after the sort.
        keys: list[Json] = []
        extra_keys: list[E] = []
        # In an ORDER BY expression, a bare name is the output column of that
        # name, as in DuckDB (`qualify` leaves it bare). Only a written alias
        # or a column names one: `qualify` aliases `i::BOOL` as `i`, which
        # DuckDB names `CAST(i AS BOOLEAN)`, so `ORDER BY i` is the column `i`.
        # An ordinal, which `qualify` writes as that made-up alias, keeps it.
        by_name = [
            n if _names_output(e) else "" for n, e in zip(names, node.expressions, strict=True)
        ]
        aliased = Bound(bound, grouped=bound.grouped)
        for n, e in zip(by_name, outs, strict=True):
            if n:
                aliased.setdefault(sge.column(n), e)
        if (order := node.args.get("order")) is not None:
            for o in order.expressions:
                written = o.this.meta.get("written", False)
                i = self.output_index(o.this, by_name if written else names, node.expressions)
                if i is None:
                    if distinct is not None:
                        raise Unsupported(
                            f"ORDER BY {_shown(o.this)} of a SELECT DISTINCT must be an "
                            "output column",
                            construct="SELECT DISTINCT",
                        )
                    extra_keys.append(self.expr(o.this, scope, aliased))
                    i = len(outs) + len(extra_keys) - 1
                self.ordered_by((outs + extra_keys)[i].type, o)
                desc = bool(o.args.get("desc"))
                nulls = "FIRST" if o.args.get("nulls_first") else "LAST"
                direction = f"SORT_DIRECTION_{'DESC' if desc else 'ASC'}_NULLS_{nulls}"
                keys.append({"expr": field_ref(i), "direction": direction})
        width = len(scope) + len(shared)
        rel = select(rel, width, [e.json for e in outs + extra_keys])
        if distinct is not None:
            rel = distinct_rel(rel, len(outs))
        if keys:
            rel = {"sort": {"input": rel, "sorts": keys}}
        rel = self.fetch(rel, node)
        if extra_keys:
            rel = emit_rel(rel, list(range(len(outs))))
        return rel, [Column(None, n, e.type, w) for n, e, w in zip(names, outs, shown, strict=True)]

    def unnest(
        self, rel: Json, scope: list[Column], bound: Bound, explodes: list[sge.Explode]
    ) -> tuple[Json, list[Column], Bound]:
        """`UNNEST(l)` in the select list (#348): one row per element of `l`,
        the other columns repeated, and no row for a NULL or empty list
        (`Rel.unnest`). The list is computed as a column, unnested in place."""
        if len(set(explodes)) != 1:
            raise SqlUnsupported(
                "more than one UNNEST in a SELECT is not supported yet", construct="UNNEST"
            )
        node = explodes[0]
        if node.args.get("expressions"):
            raise SqlUnsupported(
                f"{_shown(node)} with options is not supported yet", construct="UNNEST"
            )
        x = self.expr(node.this, scope, bound)
        if not x.type.is_array():
            raise SqlUnsupported(f"UNNEST of a {x.type} is not supported", construct="UNNEST")
        width = len(scope)
        rel = {"project": {"input": rel, "expressions": [x.json]}}
        detail = {"@type": "type.googleapis.com/sverify.Unnest", "column": width}
        rel = {"extensionSingle": {"input": rel, "detail": detail}}
        elem = x.type.value_type
        out = Bound(bound, grouped=bound.grouped)
        out[node] = E(field_ref(width), elem)
        return rel, [*scope, Column(None, "", elem)], out

    def lateral_unnest(
        self, rel: Json, scope: list[Column], node: sge.Unnest
    ) -> tuple[Json, list[Column]]:
        """`FROM t, UNNEST(l) AS u(x)` (or `CROSS JOIN UNNEST`): the
        select-list `UNNEST` over the relation so far, `l` reading its
        columns. One row per element, none for a NULL or empty list
        (`Rel.unnest`), as DuckDB's lateral join gives. The column is named
        as DuckDB names it: `x`, else the alias `u`, else `unnest`."""
        if len(node.expressions) != 1 or node.args.get("offset"):
            raise SqlUnsupported(
                f"FROM {_shown(node)}: an UNNEST of one list without ORDINALITY is supported",
                construct="UNNEST",
            )
        x = self.expr(node.expressions[0], scope, Bound())
        if not x.type.is_array():
            raise SqlUnsupported(f"UNNEST of a {x.type} is not supported", construct="UNNEST")
        alias = node.args.get("alias")
        columns = alias.columns if alias is not None else []
        if len(columns) > 1:
            raise SqlUnsupported(
                f"FROM {_shown(node)} names {len(columns)} columns of one list",
                construct="UNNEST",
            )
        table = alias.name if alias is not None and alias.name else None
        name = columns[0].name if columns else table or "unnest"
        width = len(scope)
        rel = {"project": {"input": rel, "expressions": [x.json]}}
        detail = {"@type": "type.googleapis.com/sverify.Unnest", "column": width}
        rel = {"extensionSingle": {"input": rel, "detail": detail}}
        return rel, [*scope, Column(table, _normalized(name), x.type.value_type, name)]

    def set_op(self, node: sge.SetOperation) -> tuple[Json, list[Column]]:
        """`UNION`, `EXCEPT`, `INTERSECT` [`ALL`] (#344): the branches at
        their common column types, named as the first. `UNION` is the model's
        union; `INTERSECT` and `EXCEPT` keep the left rows with (without) an
        equal right row, NULLs equal, by a semi (anti) join. With `ALL`, each
        side's equal rows are numbered first and the number joins too, so
        `m` and `n` copies leave `min(m, n)` (`max(m - n, 0)`)."""
        what = type(node).__name__.upper()
        if node.args.get("by_name"):
            raise SqlUnsupported(
                f"{what} BY NAME is not supported yet", construct=" ".join([what, "BY NAME"])
            )
        allowed = ("this", "expression", "distinct", "order", "limit", "offset")
        unknown = [k for k, v in node.args.items() if v and k not in allowed]
        if unknown:
            raise SqlUnsupported(
                f"{what} with {', '.join(sorted(unknown))} is not supported", construct=f"{what}"
            )
        left, lcols = self.query(node.this)
        right, rcols = self.query(node.expression)
        if len(lcols) != len(rcols):
            raise SqlUnsupported(
                f"{what} of {len(lcols)} and {len(rcols)} columns", construct=f"{what}"
            )
        n = len(lcols)
        types = [
            self.common([E(field_ref(i), a.type), E(field_ref(i), b.type)], what)
            for i, (a, b) in enumerate(zip(lcols, rcols, strict=True))
        ]
        for t, a, b in zip(types, lcols, rcols, strict=True):
            self.keyed(t, node, [a.type, b.type])

        def at_types(rel: Json, cols: list[Column]) -> Json:
            if all(_same(c.type, t) for c, t in zip(cols, types, strict=True)):
                return rel
            exprs = [
                self.to(E(field_ref(i), c.type), t).json
                for i, (c, t) in enumerate(zip(cols, types, strict=True))
            ]
            return select(rel, n, exprs)

        left, right = at_types(left, lcols), at_types(right, rcols)
        distinct = node.args.get("distinct") is not False
        if isinstance(node, sge.Union):
            op = "SET_OP_UNION_DISTINCT" if distinct else "SET_OP_UNION_ALL"
            rel: Json = {"set": {"inputs": [left, right], "op": op}}
        else:
            width = n if distinct else n + 1
            if not distinct:
                left, right = _numbered(left, n), _numbered(right, n)
            same = [
                fn("is_not_distinct_from", [field_ref(i), field_ref(width + i)], dt.boolean)
                for i in range(width)
            ]
            cond = same[0]
            for c in same[1:]:
                cond = fn("and", [cond, c], dt.boolean)
            how = (
                "JOIN_TYPE_LEFT_SEMI" if isinstance(node, sge.Intersect) else "JOIN_TYPE_LEFT_ANTI"
            )
            rel = {"join": {"left": left, "right": right, "expression": cond, "type": how}}
            rel = distinct_rel(rel, n) if distinct else emit_rel(rel, list(range(n)))
        cols = [Column(None, c.name, t, c.shown) for c, t in zip(lcols, types, strict=True)]
        names = [c.name for c in cols]
        # Sort keys that are not output columns are expressions over them,
        # computed after them and dropped after the sort.
        extra: list[E] = []
        if (order := node.args.get("order")) is not None:
            keys = []
            for o in order.expressions:
                i = self.output_index(o.this, names, [sge.column(nm) for nm in names])
                if i is None:
                    extra.append(self.expr(o.this, cols, Bound()))
                    i = n + len(extra) - 1
                self.ordered_by(cols[i].type if i < n else extra[i - n].type, o)
                desc = bool(o.args.get("desc"))
                nulls = "FIRST" if o.args.get("nulls_first") else "LAST"
                direction = f"SORT_DIRECTION_{'DESC' if desc else 'ASC'}_NULLS_{nulls}"
                keys.append({"expr": field_ref(i), "direction": direction})
            if extra:
                rel = {"project": {"input": rel, "expressions": [e.json for e in extra]}}
            rel = {"sort": {"input": rel, "sorts": keys}}
        rel = self.fetch(rel, node)
        if extra:
            rel = emit_rel(rel, list(range(n)))
        return rel, cols

    def timestamp_of(self, e: E) -> E:
        """An output column DuckDB types a TIMESTAMP that the plan holds as a
        date at midnight: the timestamp, a constant's or the cast's (#807)."""
        value = e.value if e.constant else _NO_VALUE
        return self.to(E(e.json, e.type, value), dt.timestamp(scale=6))

    def output_index(
        self, key: sge.Expression, names: list[str], outs: list[sge.Expression]
    ) -> int | None:
        """The output column a sort key names (an alias or an ordinal, which
        `qualify` writes as the alias), or the output expression it repeats."""
        if isinstance(key, sge.Column) and not key.table and key.name in names:
            return names.index(key.name)
        for i, o in enumerate(outs):
            if o.unalias() == key:
                return i
        return None

    def fetch(self, rel: Json, node: sge.Select | sge.SetOperation) -> Json:
        limit, offset = node.args.get("limit"), node.args.get("offset")
        if limit is None and offset is None:
            return rel
        body: Json = {"input": rel, "offsetExpr": literal(0, dt.int64)}
        if offset is not None:
            body["offsetExpr"] = literal(_count(offset.expression, "OFFSET"), dt.int64)
        if limit is not None:
            opts = limit.args.get("limit_options")
            if opts and (opts.args.get("percent") or opts.args.get("with_ties")):
                raise SqlUnsupported(
                    "LIMIT with PERCENT or WITH TIES is not supported yet",
                    hint="write a row count: LIMIT n",
                    construct="LIMIT",
                )
            body["countExpr"] = literal(_count(limit.expression, "LIMIT"), dt.int64)
        return {"fetch": body}

    def from_(self, node: sge.Select) -> tuple[Json, list[Column]]:
        if node.args.get("from_") is None:
            # `SELECT 1 + 1` reads one row, of one column no name can refer
            # to (the SQL printers have no relation of no columns).
            one = values_rel(ibis.schema({"": "int32"}), [[literal(0, dt.int32)]])
            return one, [Column(None, "", dt.int32)]
        rel, scope = self.source(node.args["from_"].this)
        for join in node.args.get("joins") or []:
            if method := join.args.get("method"):
                # Not the inner join of its ON: an ASOF join keeps each left
                # row's latest match, a POSITIONAL join pairs rows by position.
                rule = JOIN_METHODS.get(str(method).upper())
                if rule is None:
                    raise SqlUnsupported(
                        f"{str(method).upper()} JOIN is not supported yet",
                        construct=" ".join([str(method).upper(), "JOIN"]),
                    )
                rel, scope = rule(self, rel, scope, join)
                continue
            side, kind = (join.side or "").upper(), (join.kind or "").upper()
            on = join.args.get("on")
            if isinstance(join.this, sge.Unnest) and (
                kind == "CROSS" or (not side and not kind and on is None)
            ):
                rel, scope = self.lateral_unnest(rel, scope, join.this)
                continue
            right, cols = self.source(join.this)
            if join.args.get("using"):
                raise Unsupported(
                    "JOIN … USING is not supported; write the join with ON a.k = b.k",
                    construct="JOIN USING",
                )
            if kind == "CROSS" or (not side and not kind and on is None):
                rel = {"cross": {"left": rel, "right": right}}
                scope = scope + cols
                continue
            how = _JOIN_TYPES.get((side, kind))
            if how is None or on is None:
                what = " ".join(w for w in (side, kind) if w) or "this"
                raise SqlUnsupported(
                    f"{what} JOIN is not supported yet", construct=" ".join([what.upper(), "JOIN"])
                )
            cond = self.condition(on, scope + cols)
            rel = {"join": {"left": rel, "right": right, "expression": cond, "type": how}}
            # A semi or anti join keeps the left side's columns only.
            if kind not in ("SEMI", "ANTI"):
                scope = scope + cols
        return rel, scope

    def source(self, node: sge.Expression) -> tuple[Json, list[Column]]:
        """A relation in FROM or JOIN, and its columns under its alias."""
        # SQLGlot hangs a table's TABLESAMPLE, PIVOT and FROM-first joins on
        # the table itself; read none of them as the plain table.
        extra = sorted(k for k, v in node.args.items() if v and k not in _SOURCE_ARGS)
        if extra and isinstance(node, sge.Table | sge.Subquery):
            raise SqlUnsupported(
                f"FROM {_shown(node)} with {', '.join(extra)} is not supported yet",
                construct="FROM",
            )
        alias = node.alias_or_name
        if isinstance(node, sge.Table) and not node.args.get("db") and node.name in self.ctes:
            body, visible = self.ctes[node.name]
            saved, self.ctes = self.ctes, visible
            try:
                rel, cols = self.query(body)
            finally:
                self.ctes = saved
            return rel, [dataclasses.replace(c, table=alias) for c in cols]
        if isinstance(node, sge.Table):
            if (
                node.args.get("db")
                or node.args.get("catalog")
                or not isinstance(node.this, sge.Identifier)
            ):
                raise SqlUnsupported(
                    f"FROM {_shown(node)}: only the inputs' tables can be read",
                    hint="add the table to the tables, under its qualified name "
                    "(for example 'shop.main.orders'), as DuckDB resolves it",
                    construct="FROM",
                )
            found = self.schemas.get(node.name)
            if found is None:
                raise SqlUnsupported(
                    f"the query reads {node.name}, which is not an input",
                    hint="declare the table in the schemas, or read one that is declared",
                    construct="FROM",
                )
            name, schema = found
            # `AS p(a, b)` renames the first columns by position, as DuckDB
            # does; the others keep their names (#3773).
            names = list(schema)
            renamed = [c.name for c in node.args["alias"].columns] if node.args.get("alias") else []
            if len(renamed) > len(names):
                raise SqlUnsupported(
                    f"FROM {_shown(node)} names {len(renamed)} columns of a table "
                    f"with {len(names)}",
                    construct="FROM",
                )
            names[: len(renamed)] = renamed
            cols = [
                Column(alias, _normalized(c), t, c)
                for c, t in zip(names, schema.values(), strict=True)
            ]
            return read_rel(name, schema), cols
        if isinstance(node, sge.Subquery):
            rel, cols = self.query(node.this)
            return rel, [dataclasses.replace(c, table=alias) for c in cols]
        if (rule := SOURCES.get(type(node))) is not None:
            return rule(self, node)
        raise SqlUnsupported(f"FROM {_shown(node)} is not supported", construct="FROM")

    def windows(
        self,
        rel: Json,
        scope: list[Column],
        bound: Bound,
        wins: list[sge.Window],
    ) -> tuple[Json, list[Column], Bound]:
        """The window functions `wins` over `rel`, each a column after
        `scope`'s (and after the expressions their arguments need: the model
        reads a window function's arguments as columns)."""
        width = len(scope)
        pre: list[E] = []

        def column(e: E) -> Json:
            if column_of(e.json) is not None:
                return e.json
            pre.append(e)
            return field_ref(width + len(pre) - 1)

        funcs = [self.window(w, scope, bound, column) for w in wins]
        if pre:
            rel = {"project": {"input": rel, "expressions": [e.json for e in pre]}}
        rel = {"project": {"input": rel, "expressions": [j for js, _ in funcs for j, _ in js]}}
        cols = scope + [Column(None, "", e.type) for e in pre]
        bound = Bound(bound, grouped=bound.grouped)
        for w, (js, value) in zip(wins, funcs, strict=True):
            refs = []
            for _, t in js:
                refs.append(field_ref(len(cols)))
                cols.append(Column(None, "", t))
            v = value(refs)
            if (guard := self.guards.get(id(w))) is not None:
                # DuckDB raises where a frame bound leaves the key's type.
                # The value in THEN, whose kind the CASE has (`Expr.kind`);
                # a NULL key computes no bound.
                msg = literal("Overflow in a RANGE frame bound", dt.string)
                fail = fn("sverify_raise", [guard, msg], v.type)
                ok = fn(
                    "or",
                    [fn("not", [guard], dt.boolean), fn("is_null", [guard], dt.boolean)],
                    dt.boolean,
                )
                v = E(if_then([(ok, v.json)], fail), v.type)
            bound[w] = v
        return rel, cols, bound

    def window(
        self,
        w: sge.Window,
        scope: list[Column],
        bound: Mapping[sge.Expression, E],
        column: Callable[[E], Json],
    ) -> tuple[list[tuple[Json, Any]], Callable[[list[Json]], E]]:
        """One window function: the window functions (JSON and type) it is
        computed from, and its value from their columns."""
        if w.args.get("alias") is not None or w.args.get("first") is not None:
            raise Unsupported(
                f"{_shown(w)}: named windows are not supported yet; write the window in "
                "its OVER (…)",
                construct="WINDOW",
            )
        f = w.this
        ignore_nulls = False
        if isinstance(f, sge.RespectNulls) and isinstance(f.this, sge.FirstValue | sge.LastValue):
            f = f.this  # their default
        elif isinstance(f, sge.IgnoreNulls) and isinstance(f.this, sge.FirstValue | sge.LastValue):
            f, ignore_nulls = f.this, True
        if isinstance(f, sge.IgnoreNulls | sge.RespectNulls | sge.Filter):
            raise SqlUnsupported(
                f"{_shown(w)} is not supported yet",
                construct="FILTER"
                if isinstance(f, sge.Filter)
                else "IGNORE NULLS"
                if isinstance(f, sge.IgnoreNulls)
                else "RESPECT NULLS",
            )
        if isinstance(f, sge.First | sge.Last):
            # DuckDB's `first(x) OVER …` keeps NULLs: `first_value(x)`.
            if isinstance(f.this, sge.Order):
                raise SqlUnsupported(
                    f"{_shown(w)}: ORDER BY inside a window aggregate",
                    construct=_function(f),
                )
            f = (sge.FirstValue if isinstance(f, sge.First) else sge.LastValue)(this=f.this)
        if _AGGREGATES.get(type(f)) in _ORDERED:
            raise SqlUnsupported(
                f"{_shown(f)} over a window is not supported yet",
                construct=_function(f),
            )

        def arg(n: sge.Expression) -> E:
            return self.expr(n, scope, bound)

        args: list[Json] = []
        if type(f) in _RANKING:
            name, out = _RANKING[type(f)]
            if f.find(sge.Order) is not None:
                # `rank(ORDER BY x) OVER (… frame)` ranks by `x` within the
                # frame (#625); a plain ranking ignores the frame.
                raise SqlUnsupported(
                    f"{_shown(w)}: a ranking function with its own ORDER BY is not supported",
                    construct=_function(f),
                )
            if isinstance(f, sge.Ntile):
                n = arg(f.this)
                if not (n.constant and isinstance(n.value, int) and n.value > 0):
                    raise SqlUnsupported(
                        "ntile needs a positive integer constant",
                        CONSTANT_FIX,
                        construct="function ntile",
                    )
                args = [literal(n.value, dt.int64)]
        elif isinstance(f, sge.Lag | sge.Lead):
            name = "lag" if isinstance(f, sge.Lag) else "lead"
            x = arg(f.this)
            out = x.type
            offset = f.args.get("offset")
            k = arg(offset) if offset is not None else E({}, dt.int64, 1)
            if not (k.constant and isinstance(k.value, int) and k.value >= 0):
                raise SqlUnsupported(
                    f"{name} needs a non-negative integer constant offset",
                    CONSTANT_FIX,
                    construct=f"function {name}",
                )
            args = [column(x), literal(k.value, dt.int64)]
            if (default := f.args.get("default")) is not None:
                d = arg(default)
                t = self.common([x, d], name)
                if not _same(t, x.type):
                    raise SqlUnsupported(
                        f"{name} with a default of another type is not supported",
                        construct=f"function {name}",
                    )
                args.append(self.to(d, t).json)
        elif isinstance(f, sge.FirstValue | sge.LastValue | sge.NthValue):
            x = arg(f.this)
            out = x.type
            name = (
                "first_value"
                if isinstance(f, sge.FirstValue)
                else "last_value"
                if isinstance(f, sge.LastValue)
                else "nth_value"
            )
            args = [column(x)]
            if ignore_nulls:
                # `FIRST_VALUE(x IGNORE NULLS)`: the measure `first` (`last`)
                # over the frame, which skips NULLs and takes the frame's rows
                # in the window's order (`Parse.parseWindow`, #811).
                agg = "first" if isinstance(f, sge.FirstValue) else "last"
                fn = self.window_json(w, agg, args, scope, bound, column)
                fn["windowFunction"]["outputType"] = type_json(out)
                return [(fn, out)], lambda refs: E(refs[0], out)
            if isinstance(f, sge.NthValue):
                k = arg(f.args["offset"])
                if not (k.constant and isinstance(k.value, int) and k.value > 0):
                    raise SqlUnsupported(
                        "nth_value needs a positive integer constant",
                        CONSTANT_FIX,
                        construct="function nth_value",
                    )
                args.append(literal(k.value, dt.int64))
        elif _AGGREGATES.get(type(f)) in (*_PAIRED, *_HOLISTIC):
            # Lean's `parseWindow` refuses them too.
            raise SqlUnsupported(
                f"{_shown(f)} over a window is not supported",
                construct=_function(f),
            )
        elif type(f) in AGG_RULES:
            raise SqlUnsupported(
                f"{_shown(f)} over a window is not supported yet",
                construct=_function(f),
            )
        elif type(f) in _AGGREGATES:
            # Each measure over the window, with its type (DuckDB's AVG of a
            # DECIMAL is a DOUBLE).
            ms, finish = self.measure(f, scope, bound, over=True)
            fns = []
            for m, t in ms:
                agg = m["measure"]
                if agg["invocation"] != "AGGREGATION_INVOCATION_ALL":
                    raise SqlUnsupported(
                        f"{_shown(w)}: DISTINCT in a window is not supported",
                        construct=_function(f),
                    )
                values = [column(E(a["value"], dt.null)) for a in agg["arguments"]]
                fn = self.window_json(w, agg["functionReference"], values, scope, bound, column)
                fn["windowFunction"]["outputType"] = agg["outputType"]
                # A variance's distribution (`Parse.parseWindow`).
                if "options" in agg:
                    fn["windowFunction"]["options"] = agg["options"]
                fns.append((fn, t))
            return fns, finish
        else:
            raise SqlUnsupported(
                f"window function {_shown(f)} is not supported yet",
                construct=_category(f),
            )
        fn = self.window_json(w, name, args, scope, bound, column)
        return [(fn, out)], lambda refs: E(refs[0], out)

    def window_json(
        self,
        w: sge.Window,
        name: str | int,
        args: list[Json],
        scope: list[Column],
        bound: Mapping[sge.Expression, E],
        column: Callable[[E], Json],
        frame: Json | None = None,
    ) -> Json:
        """A window function; its partitions and sort keys as columns (the
        model reads them so), computed before it where they are not."""
        partitions = [column(self.expr(p, scope, bound)) for p in w.args.get("partition_by") or []]
        order = w.args.get("order")
        sorts = []
        key_types = []
        for o in order.expressions if order is not None else []:
            desc = bool(o.args.get("desc"))
            nulls = "FIRST" if o.args.get("nulls_first") else "LAST"
            k = self.expr(o.this, scope, bound)
            key_types.append(k.type)
            sorts.append(
                {
                    "expr": column(k),
                    "direction": f"SORT_DIRECTION_{'DESC' if desc else 'ASC'}_NULLS_{nulls}",
                }
            )
        fr = frame or _frame(w, bool(sorts), self, key_types[0] if len(key_types) == 1 else None)
        fn = {
            "functionReference": anchor(name) if isinstance(name, str) else name,
            "partitions": partitions,
            "sorts": sorts,
            "arguments": [{"value": a} for a in args],
            **fr,
        }
        if len(key_types) == 1 and (guard := _bound_guard(fr, sorts[0], key_types[0])):
            self.guards[id(w)] = guard
        return {"windowFunction": fn}

    def filtered(self, rel: Json, scope: list[Column], where: sge.Expression) -> Json:
        """`rel` filtered by `where`. A correlated `[NOT] EXISTS` that is a
        conjunct of it is a semi (anti) join (#345), applied after the filter of
        the other conjuncts: the rows are the same in any order, and the
        safety analysis reads a condition on pairs of loose rows."""
        conjuncts = _conjuncts(where)
        joins: list[tuple[Json, Json, bool]] = []
        plain: list[sge.Expression] = []
        for c in conjuncts:
            found = self.exists_join(scope, c)
            if found is None:
                plain.append(c)
            else:
                joins.append(found)
        if not joins:
            return {"filter": {"input": rel, "condition": self.condition(where, scope)}}
        if plain:
            rel = {"filter": {"input": rel, "condition": self.condition(_and(plain), scope)}}
        for right, on, anti in joins:
            how = "JOIN_TYPE_LEFT_ANTI" if anti else "JOIN_TYPE_LEFT_SEMI"
            rel = {"join": {"left": rel, "right": right, "expression": on, "type": how}}
        return rel

    def exists_join(
        self, scope: list[Column], node: sge.Expression
    ) -> tuple[Json, Json, bool] | None:
        """`[NOT] EXISTS (SELECT … FROM r WHERE p)` and `x [NOT] IN (SELECT k FROM r
        WHERE p)` that read the outer query's columns, as the right side `r`
        (filtered by the conjuncts of `p` that read none), the join condition
        (over the outer columns then `r`'s) and whether it is an anti join. None
        where `node` is no such predicate: an uncorrelated one is an expression
        as before.

        `EXISTS` is TRUE iff some row of `r` makes `p` TRUE, which is the semi
        join's match; `NOT EXISTS` is the anti join's, and a NULL key matches
        nothing in both. `x IN (…)` is a semi join on `x = k AND p`, since a
        WHERE drops NULL like FALSE. `x NOT IN (…)` keeps a row iff no row with
        `p` TRUE equals `x` or makes the comparison NULL: an anti join on
        `p AND (x = k OR x IS NULL OR k IS NULL)`; with no such row it stays,
        also for a NULL `x`."""
        negated = isinstance(node, sge.Not) and isinstance(node.this, sge.Exists | sge.In)
        pred = node.this if negated else node
        needle = None
        if isinstance(pred, sge.Exists):
            what, query = "EXISTS", pred.this
        elif isinstance(pred, sge.In) and pred.args.get("query") is not None:
            if pred.args.get("unnest") is not None or pred.args.get("field") is not None:
                return None
            what, query, needle = "IN", pred.args["query"], pred.this
        else:
            return None
        sub = query.this if isinstance(query, sge.Subquery) else query
        if isinstance(sub, sge.SetOperation):
            # An uncorrelated UNION lifts as an expression; one that reads the
            # outer query's columns is refused by name.
            self.outer.append(scope)
            try:
                self.query(sub)
            except Unsupported as e:
                if "correlated" in str(e):
                    raise SqlUnsupported(
                        f"a set operation (UNION, EXCEPT, INTERSECT) in a correlated {what} "
                        "is not supported yet",
                        hint=f"write the {what} over one SELECT",
                        issue=345,
                        construct="CORRELATED SUBQUERY",
                    ) from e
                raise
            finally:
                self.outer.pop()
            return None
        if not isinstance(sub, sge.Select) or sub.args.get("with_"):
            return None
        self.outer.append(scope)
        try:
            right, inner = self.from_(sub)
            where = sub.args.get("where")
            parts = _conjuncts(where.this) if where is not None else []
            reads = [self.reads_outer(c, inner, scope) for c in parts]
            if not any(reads):
                return None
            self.check_exists_shape(sub, parts, reads, what)
            item = sub.expressions[0].unalias() if needle is not None else None
            if item is not None and self.reads_outer(item, inner, scope):
                raise SqlUnsupported(
                    f"the select list {_shown(item)} of a correlated IN reads the outer "
                    "query's columns",
                    hint="compare in the WHERE of the subquery: x IN (SELECT k FROM r WHERE …)",
                    issue=345,
                    construct="CORRELATED SUBQUERY",
                )
            keep = [c for c, r in zip(parts, reads, strict=True) if not r]
            if keep:
                right = {"filter": {"input": right, "condition": self.condition(_and(keep), inner)}}
        finally:
            self.outer.pop()
        both = [Column("__outer", f"c{i}", c.type) for i, c in enumerate(scope)] + [
            Column("__inner", f"c{j}", c.type) for j, c in enumerate(inner)
        ]
        corr = [_resolved(c.copy(), inner, scope) for c, r in zip(parts, reads, strict=True) if r]
        if needle is not None and item is not None:
            x = _resolved(needle.copy(), [], scope)
            k = _resolved(item.copy(), inner, [])
            nt, kt = self.expr(x, both), self.expr(k, both)
            if not nt.type.is_null() and not _same(
                self.common([nt, E({}, kt.type)], "IN"), kt.type
            ):
                raise SqlUnsupported(
                    f"IN of a {nt.type} in a subquery of {kt.type} is not supported yet",
                    construct="IN",
                )
            match: sge.Expression = sge.EQ(this=x, expression=k)
            if negated:
                # NULL on either side is a match: the row's NOT IN is NULL, not TRUE.
                for side in (x, k):
                    match = sge.Or(
                        this=match, expression=sge.Is(this=side.copy(), expression=sge.Null())
                    )
            corr = [match, *corr]
        return right, self.condition(_and(corr), both), negated

    @staticmethod
    def reads_outer(conj: sge.Expression, inner: list[Column], scope: list[Column]) -> bool:
        """Does `conj` read a column that is not `inner`'s but is `scope`'s?"""
        return any(
            not _find(col, inner) and bool(_find(col, scope)) for col in conj.find_all(sge.Column)
        )

    @staticmethod
    def check_exists_shape(
        sub: sge.Select, parts: list[sge.Expression], reads: list[bool], what: str = "EXISTS"
    ) -> None:
        """The correlated `EXISTS` and `IN` shapes that lift (#345); the others
        are refused by name."""
        for arg in ("group", "having", "distinct", "order", "limit", "offset", "qualify"):
            if sub.args.get(arg):
                raise SqlUnsupported(
                    f"{arg.upper()} in a correlated {what} is not supported yet",
                    hint="write EXISTS (SELECT 1 FROM … WHERE …) or x IN (SELECT k FROM … WHERE …)",
                    issue=345,
                    construct="CORRELATED SUBQUERY",
                )
        if what == "IN" and (len(sub.expressions) != 1 or isinstance(sub.expressions[0], sge.Star)):
            raise SqlUnsupported("an IN subquery must return one column", construct="IN")
        for e in sub.expressions if what == "EXISTS" else []:
            if not isinstance(e.unalias(), sge.Star | sge.Literal | sge.Column):
                raise SqlUnsupported(
                    f"the select list {_shown(e)} of a correlated EXISTS is not supported",
                    hint="write SELECT 1",
                    issue=345,
                    construct="EXISTS",
                )
        nested = (sge.Subquery, sge.Exists, sge.Select, sge.Window, *_AGGREGATES)
        for c, r in zip(parts, reads, strict=True):
            # One walk of `c` for every node type, not one walk per type.
            if r and c.find(*nested) is not None:
                raise SqlUnsupported(
                    f"{_shown(c)}: a subquery, window or aggregate in a condition on the "
                    "outer query's columns is not supported yet",
                    hint="write it as a join",
                    issue=345,
                    construct="CORRELATED SUBQUERY",
                )

    def nested(self, node: sge.Expression, scope: list[Column]) -> tuple[Json, list[Column]]:
        """A subquery inside an expression over `scope`."""
        self.outer.append(scope)
        try:
            return self.query(node)
        finally:
            self.outer.pop()

    def aggregate(
        self,
        rel: Json,
        scope: list[Column],
        group: sge.Group | None,
        aggs: list[sge.Expression],
        groupings: list[sge.Grouping],
        outputs: Sequence[sge.Expression] = (),
    ) -> tuple[Json, list[Column], Bound]:
        """The aggregate relation, its columns, and the expressions that are
        its columns (each grouping key, each aggregate and each
        `GROUPING(…)`)."""
        keys, sets = _grouping_sets(group, outputs)
        if any(isinstance(k, sge.Star) for k in keys):
            raise SqlUnsupported(
                "GROUP BY ALL over `*` (which is also what a query that starts with FROM selects) "
                "is not supported yet; name the columns in a SELECT",
                construct="GROUP BY ALL",
            )
        groups = [self.expr(k, scope) for k in keys]
        if group is not None:
            for g in groups:
                self.keyed(g.type, group)
        measures = [self.measure(a, scope) for a in aggs]
        parts = [p for ms, _ in measures for p in ms]
        if len(sets) == 1 and not groupings:
            body: Json = {
                "input": rel,
                "groupingExpressions": [g.json for g in groups],
                "groupings": (
                    [{"expressionReferences": list(range(len(groups)))}] if groups else []
                ),
                "measures": [m for m, _ in parts],
            }
            agg: Json = {"aggregate": body}
        else:
            agg = self.grouping_sets(rel, keys, groups, sets, parts, groupings)
        types = [g.type for g in groups] + [t for _, t in parts] + [dt.int64] * len(groupings)
        bound = Bound(
            {k: E(field_ref(i), types[i], midnight=groups[i].midnight) for i, k in enumerate(keys)},
            grouped=True,
        )
        j = len(keys)
        for a, (ms, finish) in zip(aggs, measures, strict=True):
            bound[a] = finish([field_ref(j + i) for i in range(len(ms))])
            j += len(ms)
        for g in groupings:
            bound[g] = E(field_ref(j), dt.int64)
            j += 1
        cols = [Column(None, f"_{i}", t) for i, t in enumerate(types)]
        return agg, cols, bound

    def grouping_sets(
        self,
        rel: Json,
        keys: list[sge.Expression],
        groups: list[E],
        sets: list[list[int]],
        parts: list[tuple[Json, Any]],
        groupings: list[sge.Grouping],
    ) -> Json:
        """GROUP BY with several grouping sets (or `GROUPING(…)`): one
        aggregate per set, each with every key (NULL where the set leaves it
        out), the measures, and the value of each `GROUPING(…)` in that set,
        all UNION ALL'd, as DuckDB computes them."""
        branches = []
        for s in sets:
            ms = [copy.deepcopy(m) for m, _ in parts]
            if not s and not ms:
                # The model's aggregate without keys needs a measure.
                ms = [_count_star()]
            body = {
                "input": copy.deepcopy(rel),
                "groupingExpressions": [copy.deepcopy(groups[i].json) for i in s],
                "groupings": [{"expressionReferences": list(range(len(s)))}] if s else [],
                "measures": ms,
            }
            exprs = [
                field_ref(s.index(i)) if i in s else literal(None, g.type)
                for i, g in enumerate(groups)
            ]
            exprs += [field_ref(len(s) + j) for j in range(len(parts))]
            exprs += [literal(_grouping_value(g, keys, s), dt.int64) for g in groupings]
            branches.append(project_rel({"aggregate": body}, len(s) + len(ms), exprs))
        return {"set": {"inputs": branches, "op": "SET_OP_UNION_ALL"}}

    def measure(
        self,
        node: sge.Expression,
        scope: list[Column],
        bound: Mapping[sge.Expression, E] | None = None,
        *,
        over: bool = False,
    ) -> tuple[list[tuple[Json, Any]], Callable[[list[Json]], E]]:
        """An aggregate's measures (JSON and type), and its value from their
        columns: one measure, or with DuckDB's semantics, those the generated
        lift computes `avg` of an integer from, and the partial sums of a
        dialect whose `sum` raises at one (`Surface.partial_sums`), which wait
        `over` a window."""
        where = None
        if isinstance(node, sge.Filter):
            # `agg(…) FILTER (WHERE c)`: the rows where `c` is TRUE.
            where = self.condition(node.expression.this, scope, bound)
            node = node.this
        name = _AGGREGATES[type(node)]
        if name in _HOLISTIC:
            return self.holistic(node, name, where, scope, bound)
        if name in _ORDERED:
            return self.ordered(node, name, where, scope, bound)
        agg_rule = AGG_RULES.get(type(node))
        # The argument, and any more; a black box's aggregate (`blackbox.py`)
        # names itself in `this` and takes its argument in `expressions`.
        boxed = isinstance(node, sge.AnonymousAggFunc)
        arg, *more = node.expressions if boxed else [node.this, *node.expressions]
        distinct = isinstance(arg, sge.Distinct)
        if distinct:
            if len(arg.expressions) != 1:
                raise SqlUnsupported(
                    f"{_shown(node)}: DISTINCT of several values is not supported",
                    construct=_function(node),
                )
            arg = arg.expressions[0]
        if isinstance(node, sge.Count) and (arg is None or isinstance(arg, sge.Star)):
            args: list[E] = []
            out: Any = dt.int64
        elif name in _PAIRED:
            if distinct:
                raise SqlUnsupported(
                    f"{_shown(node)}: DISTINCT is not supported",
                    construct=_function(node),
                )
            args = [self.expr(a, scope, bound) for a in (arg, node.expression)]
            for a in args:
                if not (a.type.is_integer() or a.type.is_float64()):
                    raise SqlUnsupported(
                        f"{name} of {a.type} is not supported",
                        construct=_function(node),
                    )
            out = dt.float64
        else:
            # DuckDB's `min(x, n)`: SQLGlot from 30.35 puts `n` in `count`.
            if not isinstance(node, sge.Count) and (more or node.args.get("count") is not None):
                raise SqlUnsupported(
                    f"{_shown(node)} takes one argument",
                    hint="call it with one argument",
                    construct=_function(node),
                )
            a = self.expr(arg, scope, bound)
            if a.midnight:
                a = self.timestamp_of(a)  # DuckDB's TIMESTAMP (#807)
            args = [a]
            t = a.type
            if agg_rule is not None:
                name, out = agg_rule(self, node, a)
            elif name == "count":
                out = dt.int64
            elif name in ("min", "max"):
                self.ordered_by(t, node)
                if isinstance(node, sge.LogicalAnd | sge.LogicalOr) and not t.is_boolean():
                    raise SqlUnsupported(
                        f"{_shown(node)} of {t} is not supported",
                        construct=_function(node),
                    )
                out = t
            elif not _numeric(t):
                raise SqlUnsupported(
                    f"{name} of {t} is not supported",
                    construct=_function(node),
                )
            elif name in ("variance", "std_dev"):
                if t.is_decimal():
                    raise SqlUnsupported(
                        f"{_shown(node)}: {name} of a DECIMAL is not supported yet",
                        construct=_function(node),
                    )
                out = dt.float64
            elif t.is_decimal() and (
                d := self.surface.decimal_measure(name, (t.precision, t.scale))
            ):
                # The dialect's type (`Surface.decimal_measure`).
                out = _decimal(*d)
            elif name == "sum" and t.is_integer():
                # DuckDB sums integers as HUGEINTs; the plan's 64-bit sum
                # raises where one leaves 64 bits (#202), as the written
                # SQL's cast back to BIGINT does.
                out = dt.int64
            else:
                # A double, and DuckDB's AVG of a DECIMAL: the plan says so, and
                # Lean divides the exact sum by the count in doubles.
                out = dt.float64
        invocation = "AGGREGATION_INVOCATION_DISTINCT" if distinct else "AGGREGATION_INVOCATION_ALL"
        if name == "corr" and self.profile.corr_degenerate != self.surface.native.corr_degenerate:
            self.differences.append(difference("corr_degenerate", _category(node), _shown(node)))
        if args:
            self.signature(node, [a.type for a in args], out)
        if name in ("sum", "avg") and args and (gen := _generated_agg(self, name, args[0])):
            # DISTINCT and FILTER apply to each measure alike.
            parts = [
                {
                    "functionReference": anchor(f),
                    "arguments": [{"value": j} for j in js],
                    "outputType": type_json(t),
                    "invocation": invocation,
                }
                for f, js, t in gen.parts
            ]
            types, finish = [t for _, _, t in gen.parts], gen.finish
        elif name == "corr" and self.profile.corr_degenerate == "NAN":
            return _nan_corr(args, out, invocation, where)
        else:
            # Pending generation (#268), but for `avg` of an integer, and `sum` and
            # `avg` of a double.
            parts = [
                {
                    "functionReference": anchor(name),
                    "arguments": [{"value": a.json} for a in args],
                    "outputType": type_json(out),
                    **({"options": _overflow(self, out)} if name == "sum" else {}),
                    **(
                        {"options": [_distribution(isinstance(node, _POPULATION))]}
                        if name in ("variance", "std_dev")
                        else {}
                    ),
                    "invocation": invocation,
                }
            ]
            types, finish = [out], lambda refs: E(refs[0], out)
        if name in ("sum", "avg") and args:
            found = self.surface.partial_sums(name, args[0].type)
            acc, fact = found if found is not None else (None, "")
            # Unreachable from Spark until its lift reads windows (#3499): the
            # guard keeps a frame's order, which is not any order, refused.
            if acc is not None and over:
                raise SqlUnsupported(
                    f"{_shown(node)} over a window: a partial sum of {name} raises in "
                    f"{self.surface.title} by the order of the rows, which is not read "
                    "over a window yet",
                    issue=self.surface.issue,
                    construct=_function(node),
                )
            if acc is not None:
                parts += _partial_sums(self, args[0], acc, invocation)
                types += [acc, acc]
                width = f"{acc.precision} digits" if acc.is_decimal() else f"{8 * acc.nbytes} bits"
                seen = self.partial_sums.setdefault(width, {})
                seen[(name, self.surface.title, fact)] = None
        filt = {"filter": where} if where is not None else {}
        return [({"measure": m, **filt}, t) for m, t in zip(parts, types, strict=True)], finish

    def ordered(
        self,
        node: sge.Expression,
        name: str,
        where: Json | None,
        scope: list[Column],
        bound: Mapping[sge.Expression, E] | None,
    ) -> tuple[list[tuple[Json, Any]], Callable[[list[Json]], E]]:
        """`string_agg(x, sep)`, `list(x)` (`array_agg`), `first(x)`, `last(x)` and
        `any_value(x)`, each with an optional `ORDER BY` of columns (#810);
        `string_agg` also with `DISTINCT`, without one.
        `string_agg` skips NULLs, as the model's measure does; DuckDB's
        `list`, `first` and `last` keep them, so their measure takes `[x]`,
        never NULL: `flatten(array_agg([x]))` and `first([x])[1]`. Without
        an ORDER BY the order is the engine's: the plan verifies, and its
        value is reported as the engine's choice (#505)."""
        arg = node.this
        order = None
        if isinstance(arg, sge.Order):
            order, arg = arg, arg.this
        distinct = isinstance(arg, sge.Distinct)
        if distinct and name == "string_agg" and order is None:
            # Each distinct value once (`Measure.distinct`), NULLs skipped.
            arg = arg.expressions[0] if len(arg.expressions) == 1 else None
        elif distinct:
            # `list(DISTINCT …)`: the checker's `array_agg` has no DISTINCT yet.
            raise SqlUnsupported(
                f"{_shown(node)}: DISTINCT is not supported"
                + (" with ORDER BY" if name == "string_agg" else ""),
                construct=_function(node),
            )
        if arg is None:
            raise SqlUnsupported(f"{_shown(node)} takes one value", construct=_function(node))
        a = self.expr(arg, scope, bound)
        if a.midnight:
            raise Unsupported(
                f"{_shown(node)}: an aggregate of a DATE at midnight that DuckDB types a "
                "TIMESTAMP is not supported yet; CAST it to DATE first",
                construct=_function(node),
            )
        t = a.type
        sorts: list[Json] = []
        for o in order.expressions if order is not None else []:
            key = self.expr(o.this, scope, bound).json
            if "selection" not in key or "expression" in key["selection"]:
                raise SqlUnsupported(
                    f"{_shown(node)}: ORDER BY a column only",
                    "order by a column: compute the expression in an earlier select",
                    construct=_function(node),
                )
            desc = bool(o.args.get("desc"))
            nulls = "FIRST" if o.args.get("nulls_first") else "LAST"
            sorts.append(
                {
                    "expr": key,
                    "direction": f"SORT_DIRECTION_{'DESC' if desc else 'ASC'}_NULLS_{nulls}",
                }
            )
        args = [a.json]
        if name == "string_agg":
            if not (t.is_string() or t.is_null()):
                raise Unsupported(
                    f"{_shown(node)} of {t} is not supported; cast it to VARCHAR",
                    construct=_function(node),
                )
            sep = node.args.get("separator")
            s_ = self.expr(sep, scope, bound) if sep is not None else E({}, dt.string, ",")
            if not (s_.constant and isinstance(s_.value, str)):
                raise SqlUnsupported(
                    f"{_shown(node)} needs a constant separator",
                    CONSTANT_FIX,
                    construct=_function(node),
                )
            args.append(literal(s_.value, dt.string))
            out: Any = dt.string
            finish: Callable[[list[Json]], E] = lambda refs: E(refs[0], dt.string)  # noqa: E731
        elif isinstance(node, sge.AnyValue):
            # `any_value` skips NULLs: the model's `first`, of the non-NULL
            # values in the ORDER BY's order, as the Ibis producer writes
            # `arbitrary()` and `first()` (#1920, #55).
            if node.args.get("expressions") or node.args.get("expression"):
                raise SqlUnsupported(
                    f"{_shown(node)} takes one argument",
                    hint="call it with one argument",
                    construct=_function(node),
                )
            out = t
            finish = lambda refs: E(refs[0], t)  # noqa: E731
        else:
            if node.args.get("expressions") or node.args.get("expression"):
                raise SqlUnsupported(
                    f"{_shown(node)} takes one argument",
                    hint="call it with one argument",
                    construct=_function(node),
                )
            if t.is_null():
                raise Unsupported(
                    f"{_shown(node)} of NULL has no type; cast it",
                    construct=_function(node),
                )
            if t.is_decimal():
                # The model holds a decimal unscaled; inside a list nothing rescales it.
                raise SqlUnsupported(
                    f"{_shown(node)} of a DECIMAL is not supported yet",
                    construct=_function(node),
                )
            one = dt.Array(value_type=t)
            # `[x]`: a list, never NULL, so the measure keeps the rows where
            # `x` is NULL, as DuckDB does.
            args = [fn("list_prepend", [a.json, literal([], one)], one)]
            if name == "array_agg":
                out = dt.Array(value_type=one)
                flat = dt.Array(value_type=t)
                finish = lambda refs: E(fn("flatten", [refs[0]], flat), flat)  # noqa: E731
            else:
                out = one
                finish = lambda refs: E(  # noqa: E731
                    {
                        "selection": {
                            "directReference": {"listElement": {"offset": 0}},
                            "expression": refs[0],
                        }
                    },
                    t,
                )
        measure: Json = {
            "functionReference": anchor(name),
            "arguments": [{"value": j} for j in args],
            "outputType": type_json(out),
            "invocation": (
                "AGGREGATION_INVOCATION_DISTINCT" if distinct else "AGGREGATION_INVOCATION_ALL"
            ),
            **({"sorts": sorts} if sorts else {}),
        }
        if name == "array_agg":
            # The model's `array_agg` is of the rows its filter keeps, which
            # must skip NULLs; `[x]` is never NULL.
            keep = fn("is_not_null", [args[0]], dt.boolean)
            where = keep if where is None else fn("and", [where, keep], dt.boolean)
        filt = {"filter": where} if where is not None else {}
        return [({"measure": measure, **filt}, out)], finish

    def holistic(
        self,
        node: sge.Expression,
        name: str,
        where: Json | None,
        scope: list[Column],
        bound: Mapping[sge.Expression, E] | None,
    ) -> tuple[list[tuple[Json, Any]], Callable[[list[Json]], E]]:
        """`median`, `quantile_cont`/`quantile_disc`, `mode` and `arg_min`/
        `arg_max` (#53), as `Parse.parseMeasure` reads them: a quantile's
        fraction is a decimal constant, `mode` needs an `ORDER BY` to break
        its ties, and `arg_min` orders by a column."""
        arg = node.this
        order = None
        if isinstance(arg, sge.Order):
            # `mode(x ORDER BY …)`
            order, arg = arg, arg.this
        distinct = isinstance(arg, sge.Distinct)
        q = node.args.get("quantile") or node.expression
        if distinct:
            if len(arg.expressions) == 2 and q is None and name.startswith("quantile_"):
                # SQLGlot up to 30.8 reads `quantile_cont(DISTINCT x, 0.9)` with
                # the fraction inside the DISTINCT.
                q = arg.expressions[1]
            elif len(arg.expressions) != 1:
                raise SqlUnsupported(
                    f"{_shown(node)}: DISTINCT of several values is not supported",
                    construct=_function(node),
                )
            arg = arg.expressions[0]
        if arg is None:
            raise SqlUnsupported(f"{_shown(node)} needs an argument", construct=_function(node))
        a = self.expr(arg, scope, bound)
        if a.midnight:
            a = self.timestamp_of(a)  # DuckDB's TIMESTAMP (#807)
        t = a.type
        args = [a.json]
        sorts: list[Json] = []
        if name == "median" and (t.is_temporal() or t.is_timestamp() or t.is_float32()):
            # DuckDB interpolates the median of dates, timestamps and FLOATs, as
            # `quantile_cont` does (a FLOAT or a timestamp comes back): the
            # lower middle the model takes is another value (#2153). The
            # model reads `quantile_cont` of integers and doubles only.
            raise SqlUnsupported(
                f"{_shown(node)} of {t} is not supported: DuckDB interpolates it as "
                "quantile_cont does, which the model reads for integers and doubles only",
                hint="use quantile_disc(x, 0.5) for the lower middle, or cast to DOUBLE",
                construct=_function(node),
            )
        if name == "median" and not _numeric(t):
            # DuckDB's median of other ordered values is the 0.5 quantile_disc.
            name = "quantile_disc"
            args.append(decimal_literal("0.5", dt.Decimal()))
        elif name in ("quantile_cont", "quantile_disc"):
            if isinstance(q, sge.Neg):
                # DuckDB reads a negative fraction from the largest value.
                raise SqlUnsupported(
                    f"{_shown(node)}: the fraction must be between 0 and 1",
                    construct=_function(node),
                )
            if not (isinstance(q, sge.Literal) and not q.is_string):
                raise SqlUnsupported(
                    f"{_shown(node)}: the fraction must be one number",
                    construct=_function(node),
                )
            if not 0 <= Decimal(q.this) <= 1:
                raise SqlUnsupported(
                    f"{_shown(node)}: the fraction must be between 0 and 1",
                    construct=_function(node),
                )
            args.append(decimal_literal(q.this, dt.Decimal()))
        if name in ("median", "quantile_cont"):
            if t.is_decimal():
                raise Unsupported(
                    f"{_shown(node)} of {t} {QUANTILE_OF_DECIMAL}; cast it to DOUBLE first",
                    construct=_function(node),
                )
            if not (t.is_integer() or t.is_float64()):
                raise SqlUnsupported(
                    f"{_shown(node)} of {t} is not supported",
                    construct=_function(node),
                )
            out: Any = dt.float64
        else:
            out = t
        if name == "mode":
            if order is None:
                raise Unsupported(
                    f"{_shown(node)} breaks ties in the engine's order; give it an order "
                    "(mode(x ORDER BY x) takes the smallest of the most frequent values)",
                    construct=_function(node),
                )
            for o in order.expressions:
                key = self.expr(o.this, scope, bound).json
                if "selection" not in key:
                    raise SqlUnsupported(
                        f"{_shown(node)}: ORDER BY a column only",
                        "order by a column: compute the expression in an earlier select",
                        construct=_function(node),
                    )
                desc = bool(o.args.get("desc"))
                nulls = "FIRST" if o.args.get("nulls_first") else "LAST"
                sorts.append(
                    {
                        "expr": key,
                        "direction": f"SORT_DIRECTION_{'DESC' if desc else 'ASC'}_NULLS_{nulls}",
                    }
                )
        elif order is not None:
            raise SqlUnsupported(
                f"{_shown(node)}: ORDER BY in {name} is not supported",
                construct=_function(node),
            )
        if name in ("arg_min", "arg_max"):
            if node.args.get("count") is not None:
                # `arg_max(x, y, n)`: a list of the `n` best.
                raise SqlUnsupported(
                    f"{_shown(node)}: {name} of the n best is not supported yet",
                    construct=_function(node),
                )
            if distinct:
                raise SqlUnsupported(
                    f"{_shown(node)}: DISTINCT is not supported",
                    construct=_function(node),
                )
            by = self.expr(node.expression, scope, bound).json
            if "selection" not in by:
                raise SqlUnsupported(
                    f"{_shown(node)} orders by a column only",
                    "order by a column: compute the expression in an earlier select",
                    construct=_function(node),
                )
            args.append(by)
        measure: Json = {
            "functionReference": anchor(name),
            "arguments": [{"value": j} for j in args],
            "outputType": type_json(out),
            "invocation": (
                "AGGREGATION_INVOCATION_DISTINCT" if distinct else "AGGREGATION_INVOCATION_ALL"
            ),
            **({"sorts": sorts} if sorts else {}),
        }
        filt = {"filter": where} if where is not None else {}
        return [({"measure": measure, **filt}, out)], lambda refs: E(refs[0], out)

    # -- expressions -------------------------------------------------------

    def condition(
        self,
        node: sge.Expression,
        scope: list[Column],
        bound: Mapping[sge.Expression, E] | None = None,
    ) -> Json:
        e = self.expr(node, scope, bound)
        if not (e.type.is_boolean() or e.type.is_null()):
            raise SqlUnsupported(
                f"{_shown(node)} is a {e.type}, not a condition", construct="CONDITION"
            )
        return e.json

    def expr(
        self,
        node: sge.Expression,
        scope: list[Column],
        bound: Mapping[sge.Expression, E] | None = None,
    ) -> E:
        bound = bound or {}
        if node in bound:
            return bound[node]
        if self.shared is not None and type(node) not in _STRICT:
            # Below this node some rows may skip an operand, so binding it
            # below the SELECT list could evaluate it where the query does
            # not: nothing under it is bound.
            saved, self.shared = self.shared, None
            try:
                return self.expr(node, scope, bound)
            finally:
                self.shared = saved
        if getattr(bound, "grouped", False) and isinstance(node, sge.Column):
            raise SqlUnsupported(
                f"column {_shown(node)} must be in GROUP BY or inside an aggregate",
                construct="GROUP BY",
            )
        if type(node) in _AGGREGATES:
            raise SqlUnsupported(
                f"aggregate {_shown(node)} is not allowed here",
                hint="use it in the SELECT list or in HAVING, or compute it in a subquery",
                construct=_function(node),
            )
        if node.args.get("negate"):
            # SQLGlot writes `s NOT LIKE p` as `LIKE` with `negate`.
            inner = node.copy()
            inner.set("negate", None)
            e = self.expr(inner, scope, bound)
            return E(fn("not", [_bool_json(self, e)], dt.boolean), dt.boolean)
        rule = self.surface.translations.get(type(node)) or RULES.get(type(node))
        if rule is None:
            raise SqlUnsupported(
                f"{_shown(node)} is not supported yet",
                construct=_category(node),
            )
        operands: list[Any] = []

        def sub(n: sge.Expression) -> E:
            e = self.expr(n, scope, bound)
            operands.append(e.type)
            return e

        try:
            return self.read(rule(self, node, sub, scope), node, operands)
        except Unsupported as e:
            if e.sql is None:  # the innermost node being read is the fragment (#700)
                e.sql = _shown(node)
            raise

    def read(self, e: E, node: sge.Expression, operands: Sequence[Any]) -> E:
        """`e`, the value of `node` of operands of the types `operands`, where
        the dialect reads the construct at that signature (`Surface.values`)."""
        values = self.surface.values
        if values is not None and not values(type(node).__name__, operands, e.type):
            raise SqlUnsupported(
                f"{_shown(node)} is a {e.type}, a type {self.surface.title} SQL is not read "
                "with yet",
                issue=self.surface.issue,
                construct=_category(node),
            )
        return e

    def signature(self, node: sge.Expression, operands: Sequence[Any], result: Any) -> None:
        """Refuse an aggregate `node` of operands of the types `operands` and a `result`,
        where the dialect does not read it at that signature (`Surface.values`)."""
        values = self.surface.values
        if values is not None and not values(type(node).__name__, operands, result):
            raise SqlUnsupported(
                f"{_shown(node)} of {', '.join(map(str, operands))} is not read in "
                f"{self.surface.title} SQL yet",
                issue=self.surface.issue,
                construct=_category(node),
            )

    def keyed(self, t: Any, node: sge.Expression, operands: Sequence[Any] = ()) -> None:
        """Refuse a key of type `t`, of `node` (`GROUP BY`, `DISTINCT` or a set
        operation), where the dialect does not read that construct over it
        (`Surface.values`, with the key as the result and `operands`, the
        types it is brought from, as the operands; the key itself by default)."""
        values = self.surface.values
        if values is not None and not values(type(node).__name__, list(operands) or [t], t):
            raise SqlUnsupported(
                f"{_shown(node)} compares {t} values, which {self.surface.title} SQL is not "
                "read with yet",
                issue=self.surface.issue,
                construct=_category(node),
            )

    def ordered_by(self, t: Any, node: sge.Expression) -> None:
        """Refuse an order of `t`, `node`'s, that the dialect's facts do not
        state (`Surface.orders`)."""
        if self.surface.orders is not None and not self.surface.orders(t):
            raise SqlUnsupported(
                f"{_shown(node)} orders {t} values, an order {self.surface.title} SQL is not "
                "read with yet",
                issue=self.surface.issue,
                construct=_category(node),
            )

    def column(self, node: sge.Column, scope: list[Column]) -> E:
        table, name = node.table, node.name
        found = [
            i for i, c in enumerate(scope) if c.name == name and (not table or c.table == table)
        ]
        if len(found) != 1:
            if not found and any(
                c.name == name and (not table or c.table == table) for o in self.outer for c in o
            ):
                raise Unsupported(
                    f"correlated subqueries are not supported yet (it reads {_shown(node)}); "
                    "write it as a join (#345 for EXISTS and IN, #813 for the rest)",
                    construct="CORRELATED SUBQUERY",
                )
            what = "unknown" if not found else "ambiguous"
            raise SqlUnsupported(f"{what} column {_shown(node)}", construct="COLUMN")
        return E(field_ref(found[0]), scope[found[0]].type)

    def to(self, e: E, t: Any, *, written: bool = False) -> E:
        """`e` as a `t`: a constant as a literal of `t`, else a cast. Once
        typed, an integer literal is no longer one for `common`:
        `CAST(100 AS INTEGER)` is an INTEGER next to a TINYINT. A `written`
        `CAST` is not a conversion the dialect makes by itself, so
        `Surface.coerces` doesn't read it; `Surface.values` reads its
        signature."""
        if _same(e.type, t):
            return dataclasses.replace(e, literal=False) if e.literal else e
        coerces = self.surface.coerces
        if not written and coerces is not None and not e.type.is_null() and not coerces(e.type, t):
            raise SqlUnsupported(
                f"{self.surface.title} SQL converts a {e.type} to a {t} here, which is not "
                "read yet: write the CAST",
                issue=self.surface.issue,
                construct="IMPLICIT CAST",
            )
        if e.constant:
            v = e.value
            if v is not None:
                if t.is_float64():
                    # A DECIMAL has one zero, so its cast is `+0.0`, as DuckDB's is
                    # (duckdb-literal-sign): Python's `Decimal('-0.0')` keeps a sign
                    # the type has not, which `+ 0.0` drops (#2799).
                    v = float(v) + 0.0 if isinstance(v, Decimal) else float(v)
                elif t.is_float32():
                    # The checker folds the cast, rounding once as DuckDB does, or
                    # refuses where it cannot (ruling 186 P3, `castConst`).
                    v = None
                elif t.is_decimal():
                    # A double's exact binary value: `_fits` folds it only
                    # where the decimal holds it exactly (10.0, 2.5, not 0.1).
                    v = Decimal(v)
                elif t.is_integer() and isinstance(v, Decimal):
                    v = None if v != v.to_integral_value() else int(v)
                elif t.is_timestamp() and type(v) is dt_.date:
                    v = dt_.datetime.combine(v, dt_.time())
            # A constant becomes a literal of `t` only where it fits; else
            # the cast is written, which raises where DuckDB's does.
            if (v is not None and _fits(v, t)) or e.value is None:
                return E(literal(v, t), t, v)
        if e.type.is_null():
            return E(literal(None, t), t, None)
        # A DATE as a TIMESTAMP is its midnight (`UnFn.dateTime`, #807).
        return E(cast_json(e.json, t), t)

    def _integer_common(self, es: list[E], what: str) -> Any:
        """The type DuckDB brings integer operands to: the widest. An integer
        literal next to a narrower integer operand takes that operand's type
        where its value fits, so `tinyint_col + 100` is a TINYINT and raises
        past 127; one that does not fit keeps its own type and the operand
        widens (`duckdb-coerce-int-literal-width`, source `cast_rules.cpp`).
        Only the contexts in `_LITERAL_TYPED` were probed; in any other a
        literal next to a TINYINT or SMALLINT is refused."""
        ints = [e for e in es if not e.type.is_null()]

        def is_literal(e: E) -> bool:
            return e.literal and e.type.is_integer()

        lits = [e for e in ints if is_literal(e)]
        rest = [e.type for e in ints if not is_literal(e)]
        if not lits or not rest:
            return max((e.type for e in ints), key=lambda t: t.nbytes).copy(nullable=True)
        base = max(rest, key=lambda t: t.nbytes)
        if base.nbytes < 4 and what not in _LITERAL_TYPED:
            raise SqlUnsupported(
                f"{what} of a {base} and an integer literal is not supported yet: DuckDB types "
                f"the literal as the {base} where it fits; write `CAST({lits[0].value} AS INTEGER)`"
                " (an INTEGER) or cast the column",
                construct="INTEGER LITERAL",
            )
        wide = [e.type for e in lits if not _fits(e.value, base)]
        return max([base, *wide], key=lambda t: t.nbytes).copy(nullable=True)

    def common(self, es: list[E], what: str, sum_digits: bool = False) -> Any:
        """The type DuckDB brings `es` to as one value: the widest integer;
        a double if one is; a float32 if one is; else a decimal with the most integer digits and
        the largest scale (plus a digit for `+` and `-`)."""
        ts = [e.type for e in es if not e.type.is_null()]
        if not ts:
            return dt.null
        if all(_numeric(t) or t.is_float32() for t in ts):
            if any(t.is_float64() for t in ts):
                return dt.float64
            # DuckDB brings a REAL and an integer or a decimal to a REAL
            # (`0.3::REAL = 0.3` is true), and a REAL and a DOUBLE to a DOUBLE.
            if any(t.is_float32() for t in ts):
                return dt.float32
            if any(t.is_decimal() for t in ts):
                p, s = _decimals.common(_digits(t) for t in ts)
                return _decimal(p + int(sum_digits), s)
            return self._integer_common(es, what)
        first = ts[0]
        if all(_same(t, first) for t in ts):
            return first.copy(nullable=True)
        if any(t.is_timestamp() and t.timezone is not None for t in ts):
            # DuckDB brings the other side to a TIMESTAMPTZ in the session's zone (D53).
            raise SqlUnsupported(
                f"{what} of a timestamp with a time zone and another type follows the session "
                "time zone in DuckDB; convert with x AT TIME ZONE 'UTC' (#1725)",
                issue=1725,
                construct="TIMESTAMP WITH TIME ZONE",
            )
        if all(t.is_temporal() and not t.is_time() for t in ts):
            return dt.timestamp(scale=6)
        shown = ", ".join(str(t) for t in ts)
        raise SqlUnsupported(
            f"{what} of {shown} is not supported",
            construct=what if what.isupper() else f"function {what}",
        )


# -- expression rules -------------------------------------------------------

Sub = Callable[[sge.Expression], E]
#: A rule lifts one node type: `rule(lf, node, sub, scope)`.
Rule = Callable[..., E]

#: The rule of each node type. Each area (`sql_lift/<area>.py`) registers its
#: own; `sverify.sql_lift` imports them all.
RULES: dict[type, Rule] = {}

#: The rules of the calls SQLGlot reads as `Anonymous`, by lower-cased name:
#: the black boxes' (`blackbox.py`). SQLGlot's compiled build (`sqlglot[c]`)
#: makes no instance of a subclass of its nodes, so these calls keep the
#: node SQLGlot gives them and are told apart by name (#3205).
ANONYMOUS: dict[str, Rule] = {}

#: Rewrites of the parsed tree, before its functions are checked: the black
#: boxes' (`blackbox.py`, #325) give their calls nodes under their own names. Each
#: names the node types it rewrites, and a tree with none of them skips it;
#: None runs it on every tree.
PARSE_REWRITES: list[tuple[Callable[[sge.Expr], sge.Expr], tuple[type, ...] | None]] = []


def _any_value(tree: sge.Expr) -> sge.Expr:
    """SQLGlot reads DuckDB's `any_value(x)` as `IgnoreNulls(AnyValue(x))`; it
    skips NULLs, so it is the `AnyValue` node (#319)."""

    def unwrap(n: sge.Expr) -> sge.Expr:
        if isinstance(n, sge.IgnoreNulls) and isinstance(n.this, sge.AnyValue):
            return n.this
        return n

    return tree.transform(unwrap, copy=False)


_WINDOW_PARTS = {"partition_by": "a PARTITION BY", "order": "an ORDER BY", "spec": "a frame"}


def _named_windows(tree: sge.Expr) -> sge.Expr:
    """`WINDOW w AS (…)`: each `OVER w` or `OVER (w ORDER BY …)` of the same
    SELECT written out (#319). A window that adds a PARTITION BY, a second
    ORDER BY or a second frame to the named one is refused, as SQL does."""
    for sel in list(tree.find_all(sge.Select)):
        defs = sel.args.get("windows")
        if not defs:
            continue
        named = {}
        for d in defs:
            if d.args.get("alias") is not None:
                raise SqlUnsupported(
                    f"WINDOW {d.this.name} is defined from another named window; write it out",
                    construct="WINDOW",
                )
            named[_normalized(d.this)] = d
        sel.set("windows", None)
        for w in list(sel.find_all(sge.Window)):
            if w.find_ancestor(sge.Select) is not sel or w.args.get("alias") is None:
                continue
            base = named.get(_normalized(w.args["alias"]))
            if base is None:
                raise SqlUnsupported(
                    f"the window {w.args['alias'].name} is not defined in this SELECT",
                    hint="write the window in its OVER (…), or name one this SELECT defines",
                    construct="WINDOW",
                )
            for key in ("partition_by", "order", "spec"):
                mine, theirs = w.args.get(key), base.args.get(key)
                if mine and theirs:
                    raise SqlUnsupported(
                        f"OVER ({w.args['alias'].name} …) adds {_WINDOW_PARTS[key]} to the "
                        "named window, which SQL refuses",
                        hint="write the whole window in its OVER (…)",
                        construct="WINDOW",
                    )
                if theirs:
                    w.set(key, theirs.copy())
            w.set("alias", None)
    return tree


PARSE_REWRITES.extend([(_any_value, (sge.IgnoreNulls,)), (_named_windows, (sge.Window,))])

#: The relations in FROM of other node types (`VALUES`), each area's: the
#: relation and its columns, `rule(lf, node)`.
SOURCES: dict[type, Callable[[_Lift, Any], tuple[Json, list[Column]]]] = {}

#: The joins with a method (`ASOF`), by the method: the relation joined with
#: `join`'s right side and its columns, `rule(lf, rel, scope, join)`.
JOIN_METHODS: dict[str, Callable[[_Lift, Json, list[Column], Any], tuple[Json, list[Column]]]] = {}

#: The aggregates of nodes of their own (the black boxes', #325), each also in
#: `_AGGREGATES`: the Substrait function and output type of a measure, from
#: the node and its lifted argument.
AGG_RULES: dict[type, Callable[[_Lift, sge.Expression, E], tuple[str, Any]]] = {}


def register(rules: Mapping[type, Rule]) -> None:
    """Add one area's rules to `RULES`; each node type has one rule."""
    if dup := RULES.keys() & rules.keys():
        raise ValueError(f"rules registered twice: {sorted(t.__name__ for t in dup)}")
    RULES.update(rules)


def _fits(v: Any, t: Any) -> bool:
    """Whether the value `v` is one of `t`'s: an integer in its bounds, a
    decimal with at most its digits."""
    if t.is_integer():
        return isinstance(v, int) and t.bounds.lower <= v <= t.bounds.upper
    if t.is_decimal():
        d = Decimal(v)
        with localcontext(_decimals.EXACT):
            exact = d.quantize(Decimal(1).scaleb(-t.scale)) == d
            return exact and abs(d) < Decimal(1).scaleb(t.precision - t.scale)
    return True


def _overflow(lf: _Lift, t: Any) -> list[Json]:
    """`overflow` for exact arithmetic (integers, decimals) at the declared
    width; doubles have none."""
    return [] if t.is_float64() else [_option("overflow", lf.profile.overflow)]


def _nan_corr(
    args: list[E], out: Any, invocation: str, where: Json | None
) -> tuple[list[tuple[Json, Any]], Callable[[list[Json]], E]]:
    """DuckDB's `CORR` (`duckdb-corr`): the reference's, but NaN where that
    is NULL and some pair has no NULL (one pair, or a side whose values are
    all equal). Two measures: the correlation, and a count of those pairs."""
    pair = fn(
        "and",
        [fn("not", [fn("is_null", [a.json], dt.boolean)], dt.boolean) for a in args],
        dt.boolean,
    )
    corr = {
        "functionReference": anchor("corr"),
        "arguments": [{"value": a.json} for a in args],
        "outputType": type_json(out),
        "invocation": invocation,
    }
    pairs = {
        "functionReference": anchor("count"),
        "arguments": [],
        "outputType": type_json(dt.int64),
        "invocation": "AGGREGATION_INVOCATION_ALL",
    }
    both = pair if where is None else fn("and", [where, pair], dt.boolean)
    measures = [
        ({"measure": corr, **({"filter": where} if where is not None else {})}, out),
        ({"measure": pairs, "filter": both}, dt.int64),
    ]

    def finish(refs: list[Json]) -> E:
        r, n = refs
        degenerate = fn(
            "and",
            [
                fn("is_null", [r], dt.boolean),
                fn("gt", [n, literal(0, dt.int64)], dt.boolean),
            ],
            dt.boolean,
        )
        return E(if_then([(degenerate, literal(float("nan"), dt.float64))], r), out)

    return measures, finish


def _distribution(population: bool) -> Json:
    """The variance family's `distribution`: a sample's or a population's."""
    return _option("distribution", "POPULATION" if population else "SAMPLE")


def _bool_json(lf: _Lift, e: E) -> Json:
    if not (e.type.is_boolean() or e.type.is_null()):
        raise SqlUnsupported(f"NOT of a {e.type} is not supported", construct="NOT")
    return lf.to(e, dt.boolean).json


def _explodes(parts: list[sge.Expression | None]) -> list[sge.Explode]:
    """The `UNNEST`s of the select list (SQLGlot's `Explode`)."""
    return [x for p in parts if p is not None for x in p.find_all(sge.Explode)]


def _numbered(rel: Json, n: int) -> Json:
    """`rel` (of `n` columns) with a column numbering its equal rows 1, 2, …:
    `ROW_NUMBER() OVER (PARTITION BY` every column`)`. Equal rows are the
    same, so which gets which number does not matter."""
    fn = {
        "functionReference": anchor("row_number"),
        "partitions": [field_ref(i) for i in range(n)],
        "sorts": [],
        "arguments": [],
        "lowerBound": {"unbounded": {}},
        "upperBound": {"unbounded": {}},
        "boundsType": "BOUNDS_TYPE_ROWS",
    }
    return {"project": {"input": rel, "expressions": [{"windowFunction": fn}]}}


#: Ranking window functions: the Substrait name and the type (DuckDB's).
_RANKING: dict[type, tuple[str, Any]] = {
    sge.RowNumber: ("row_number", dt.int64),
    sge.Rank: ("rank", dt.int64),
    sge.DenseRank: ("dense_rank", dt.int64),
    sge.PercentRank: ("percent_rank", dt.float64),
    sge.CumeDist: ("cume_dist", dt.float64),
    sge.Ntile: ("ntile", dt.int64),
}


def _frame(w: sge.Window, ordered: bool, lf: _Lift | None = None, key: Any = None) -> Json:
    """The frame: the one written, else DuckDB's default, from the start of
    the partition to the current row and its peers with an ORDER BY (RANGE),
    the whole partition without. A RANGE offset over a timestamp or a date
    may be a constant `INTERVAL` of days or less (#811): the model counts it
    in microseconds (days for a date), the unit of its one sort key."""
    spec = w.args.get("spec")
    if spec is None:
        upper = {"currentRow": {}} if ordered else {"unbounded": {}}
        return {
            "lowerBound": {"unbounded": {}},
            "upperBound": upper,
            "boundsType": "BOUNDS_TYPE_RANGE",
        }
    if spec.args.get("exclude"):
        raise SqlUnsupported(
            "a window frame with EXCLUDE is not supported", construct="WINDOW FRAME"
        )
    kind = (spec.args.get("kind") or "").upper()
    if kind not in ("ROWS", "RANGE"):
        raise SqlUnsupported(f"{kind} frames are not supported", construct="WINDOW FRAME")

    def bound(value: Any, side: str | None) -> Json:
        if isinstance(value, str) and value.upper() == "UNBOUNDED":
            return {"unbounded": {}}
        if value is None or (isinstance(value, str) and value.upper() == "CURRENT ROW"):
            return {"currentRow": {}}
        if isinstance(value, sge.Interval) and lf is not None:
            n = _interval_offset(lf, value, kind, key)
        elif not (isinstance(value, sge.Literal) and not value.is_string and value.this.isdigit()):
            raise Unsupported(
                f"frame offset {value} is not supported; use an integer constant",
                construct="WINDOW FRAME",
            )
        else:
            n = int(value.this)
        if n == 0:
            return {"currentRow": {}}
        return {(side or "preceding").lower(): {"offset": str(n)}}

    return {
        "lowerBound": bound(spec.args.get("start"), spec.args.get("start_side")),
        "upperBound": bound(spec.args.get("end"), spec.args.get("end_side")),
        "boundsType": f"BOUNDS_TYPE_{kind}",
    }


def _interval_offset(lf: _Lift, value: sge.Interval, kind: str, key: Any) -> int:
    """A RANGE frame's `INTERVAL` offset in the unit of its sort key (#811):
    microseconds for a timestamp, days for a date."""
    if kind != "RANGE" or key is None or not (key.is_timestamp() or key.is_date()):
        raise SqlUnsupported(
            f"frame offset {_shown(value)} needs a RANGE frame over one timestamp or date",
            construct="WINDOW FRAME",
        )
    months, micros = lf.expr(value, [], Bound()).value
    day = 86_400_000_000
    if months or micros < 0:
        raise Unsupported(
            f"frame offset {_shown(value)}: months and years have no fixed length; "
            "use days or less",
            construct="WINDOW FRAME",
        )
    if key.is_date():
        if micros % day:
            raise SqlUnsupported(
                f"frame offset {_shown(value)} over a DATE must be whole days",
                construct="WINDOW FRAME",
            )
        return micros // day
    return micros


def _bound_guard(fr: Json, key: Json, t: Any) -> Json | None:
    """Where DuckDB raises computing a RANGE frame's bounds: it adds an
    offset to (subtracts it from) an integer key in the key's type, and a
    bound that leaves the type is an overflow (`sql_export/range_frames.test`).
    The condition on the key (a column) that a row's bound overflows, or None
    for a frame without integer offsets."""
    if fr.get("boundsType") != "BOUNDS_TYPE_RANGE" or not t.is_integer():
        return None
    bits = t.nbytes * 8
    lo, hi = -(2 ** (bits - 1)), 2 ** (bits - 1) - 1
    desc = "DESC" in key["direction"]
    k = key["expr"]
    conds = []
    for b in (fr["lowerBound"], fr["upperBound"]):
        side = "preceding" if "preceding" in b else "following" if "following" in b else None
        if side is None:
            continue
        n = int(b[side]["offset"])
        # ASC: `PRECEDING` subtracts, `FOLLOWING` adds; DESC the other way.
        if (side == "preceding") != desc:
            edge, op = lo + n, "lt"
        else:
            edge, op = hi - n, "gt"
        if lo <= edge <= hi:
            conds.append(fn(op, [k, literal(edge, t)], dt.boolean))
        else:
            conds.append(fn("is_not_null", [k], dt.boolean))
    if not conds:
        return None
    out = conds[0]
    for c in conds[1:]:
        out = fn("or", [out, c], dt.boolean)
    return out


def _windows(nodes: list[sge.Expression | None]) -> list[sge.Window]:
    """The window functions in `nodes`, each once, in order; not those of
    subqueries."""
    found: list[sge.Window] = []
    for n in nodes:
        if n is None:
            continue
        for w in n.find_all(sge.Window):
            nested = any(isinstance(p, sge.Subquery | sge.Select) for p in _parents(w, n))
            if not nested and w not in found:
                found.append(w)
    return found


def _parents(node: Any, top: Any) -> list[Any]:
    out: list[Any] = []
    p = node.parent
    while p is not None and p is not top:
        out.append(p)
        p = p.parent
    return out


def _aggregates(nodes: list[sge.Expression | None]) -> list[sge.Expression]:
    """The aggregate calls in `nodes`, each once, in order; not those of
    subqueries."""
    found: list[sge.Expression] = []

    def walk(n: sge.Expression) -> None:
        if isinstance(n, sge.Window):
            # The window's own function is not an aggregate of the query; an
            # aggregate in its arguments, partitions or order is.
            f = n.this.this if isinstance(n.this, sge.IgnoreNulls | sge.RespectNulls) else n.this
            for child in [*f.iter_expressions(), *n.iter_expressions()]:
                if child is not n.this:
                    walk(child)
            return
        if isinstance(n, sge.Subquery | sge.Select):
            return
        if isinstance(n, sge.Filter) and type(n.this) in _AGGREGATES:
            if n not in found:
                found.append(n)
            return
        if type(n) in _AGGREGATES:
            if any(type(a) in _AGGREGATES for a in n.find_all(*_AGGREGATES) if a is not n):
                raise SqlUnsupported(
                    f"nested aggregates ({_shown(n)}) are not allowed",
                    hint="compute the inner aggregate in a subquery",
                    construct=_function(n),
                )
            if n not in found:
                found.append(n)
            return
        if isinstance(n, sge.Grouping):
            return  # a column of the grouping sets, not a measure
        if isinstance(n, sge.AggFunc):
            raise SqlUnsupported(
                f"aggregate {n.sql_name()}() is not supported yet",
                construct=_function(n),
            )
        for child in n.iter_expressions():
            walk(child)

    for n in nodes:
        if n is not None:
            walk(n)
    return found


def _groupings(select: sge.Select, nodes: list[sge.Expression | None]) -> list[sge.Grouping]:
    """The `GROUPING(…)` calls of `select` in `nodes`, each once, in order;
    not those of subqueries."""
    found: list[sge.Grouping] = []
    for n in nodes:
        for g in n.find_all(sge.Grouping) if n is not None else ():
            if g.find_ancestor(sge.Select) in (select, None) and g not in found:
                found.append(g)
    return found


def _grouping_sets(
    group: sge.Group | None, outputs: Sequence[sge.Expression] = ()
) -> tuple[list[sge.Expression], list[list[int]]]:
    """GROUP BY's keys, each once, and its grouping sets, as indices into
    them: one set for a plain GROUP BY; ROLLUP, CUBE and GROUPING SETS give
    several, and several of those listed give their cross product. A key
    that is an integer constant is a position in the select list `outputs`,
    as DuckDB reads it; `qualify` writes the alias of a constant so
    (`GROUPING SETS ((k), ())` with `7 AS k` is `GROUPING SETS ((1), ())`)."""
    keys: list[sge.Expression] = []

    def index(e: sge.Expression) -> int:
        if (
            isinstance(e, sge.Literal)
            and not e.is_string
            and e.this.isdigit()
            and 1 <= int(e.this) <= len(outputs)
        ):
            e = cast(sge.Expression, outputs[int(e.this) - 1].unalias())
        for i, k in enumerate(keys):
            if k == e:
                return i
        keys.append(e)
        return len(keys) - 1

    def element(e: sge.Expression) -> list[int]:
        # An element of ROLLUP or CUBE: a key, or a tuple of keys.
        return [index(x) for x in e.expressions] if isinstance(e, sge.Tuple) else [index(e)]

    def sets_of(item: sge.Expression) -> list[list[int]]:
        if isinstance(item, sge.Rollup):
            es = [element(e) for e in item.expressions]
            return [[k for e in es[:n] for k in e] for n in range(len(es), -1, -1)]
        if isinstance(item, sge.Cube):
            es = [element(e) for e in item.expressions]
            n = len(es)
            return [
                [k for j, e in enumerate(es) if not mask >> (n - 1 - j) & 1 for k in e]
                for mask in range(2**n)
            ]
        if isinstance(item, sge.GroupingSets):
            return [s for x in item.expressions for s in sets_of(x)]
        if isinstance(item, sge.Tuple):
            return [[index(e) for e in item.expressions]]
        if isinstance(item, sge.Paren):
            return [[index(item.this)]]
        return [[index(item)]]

    # SQLGlot before 30.18 keeps ROLLUP, CUBE and GROUPING SETS in their own
    # arguments; later versions list them with the keys (#442).
    items = [] if group is None else [
        *group.expressions,
        *(x for a in ("grouping_sets", "cube", "rollup") for x in group.args.get(a) or []),
    ]  # fmt: skip
    sets: list[list[int]] = [[]]
    for item in items:
        sets = [a + [k for k in b if k not in a] for a in sets for b in sets_of(item)]
    return keys, sets


def _grouping_value(node: sge.Grouping, keys: list[sge.Expression], s: list[int]) -> int:
    """`GROUPING(a, b, …)` in the grouping set `s`: a bit per argument, the
    first the highest, set where the set leaves the key out."""
    value = 0
    for a in node.expressions:
        i = next((i for i, k in enumerate(keys) if k == a), None)
        if i is None:
            raise SqlUnsupported(
                f"{_shown(node)}: GROUPING of {_shown(a)}, which is not a key", construct="GROUPING"
            )
        value = value * 2 + (i not in s)
    return value


def _count_star() -> Json:
    return {
        "measure": {
            "functionReference": anchor("count"),
            "arguments": [],
            "outputType": type_json(dt.int64),
            "invocation": "AGGREGATION_INVOCATION_ALL",
        }
    }


def _check_export_state(tree: Any) -> None:
    """DuckDB's `agg(x) EXPORT_STATE` gives the aggregate's state, which
    SQLGlot reads as the alias `EXPORT_STATE` of the aggregate's value
    (docs/upstream/bugs/SG-9.json): refused."""
    for a in tree.find_all(sge.Alias):
        name = a.args.get("alias")
        if (
            isinstance(name, sge.Identifier)
            and not name.quoted
            and name.name.upper() == "EXPORT_STATE"
        ):
            raise Unsupported(
                f"{_shown(a)}: EXPORT_STATE is not supported (SG-9); drop it to read the "
                "aggregate's value",
                construct="EXPORT STATE",
            )


def _check_set_precedence(tree: Any) -> None:
    """Refuse `a UNION b INTERSECT c` (and with EXCEPT): SQLGlot reads the
    chain left to right, `(a UNION b) INTERSECT c`, where SQL, DuckDB and
    Spark bind INTERSECT first, `a UNION (b INTERSECT c)`
    (docs/upstream/bugs/SG-11.json). A parenthesised operand is a subquery to
    SQLGlot, and is read as written."""
    for node in tree.find_all(sge.Intersect):
        if isinstance(node.this, sge.Union | sge.Except):
            raise SqlUnsupported(
                f"INTERSECT after {_keywords(node.this)} without parentheses: SQLGlot reads "
                "it left to right, where INTERSECT binds first (SG-11)",
                hint="write the INTERSECT in parentheses: a UNION (b INTERSECT c)",
                construct="INTERSECT",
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


def _check_using(tree: Any, schemas: Mapping[str, Any]) -> None:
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
      its SELECT's keys unchecked."""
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
        group = 0  # `a, b JOIN c USING (k)` joins c to b alone
        for j in select.args.get("joins") or []:
            right = source(j.this, seen)
            if right is None:
                return None
            using = j.args.get("using")
            natural = (j.method or "").upper() == "NATURAL"
            comma = not (using or natural or j.args.get("on") or j.method or j.side or j.kind)
            if comma:
                group = len(out)
            left = out[group:]
            low = [n.lower() for n, _ in left]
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


def _count(node: sge.Expression, what: str) -> int:
    if isinstance(node, sge.Literal) and not node.is_string and node.this.isdigit():
        return int(node.this)
    raise SqlUnsupported(
        f"{what} must be a non-negative integer constant",
        CONSTANT_FIX,
        construct=f"{what}",
    )


def _name_unnest_columns(tree: sge.Expr) -> None:
    """`FROM t, UNNEST(l) AS u` as `AS u(u)`: DuckDB names the column after the
    bare alias, and binds `u` to it, where SQLGlot's `qualify` reads the
    alias as a table only."""
    for node in tree.find_all(sge.Unnest):
        alias = node.args.get("alias")
        if (
            isinstance(node.parent, sge.From | sge.Join)
            and isinstance(alias, sge.TableAlias)
            and alias.name
            and not alias.columns
        ):
            alias.set("columns", [alias.this.copy()])


def _normalized(name: str) -> str:
    """A table or column name as `qualify` normalizes it in the dialect being
    read: DuckDB's names are case-insensitive."""
    return _normalized_in(name, _current().read)


@functools.cache
def _normalized_in(name: str, dialect: str) -> str:
    """`_normalized`, once per name and dialect: a scan reads every column's."""
    return normalize_identifiers(sge.to_identifier(name), dialect=dialect).name


# --------------------------------------------------------------------------
# Entry point


def lift(
    query: str,
    schemas: Mapping[str, Any],
    semantics: str = "duckdb",
    *,
    surface: Surface,
) -> Lifted:
    """The plan of the SQL `query` over input tables of the Ibis schemas
    `schemas` (by table name), read as named tables, in the dialect of
    `surface` (DuckDB's is `sverify_duckdb.sql.DUCKDB_SQL`) with its
    `semantics` profile (DuckDB's: "duckdb" or "portable").

    Raises:
        Unsupported: The query is outside the subset, saying what; also a
            query nested deeper than Python's recursion limit.
        ValueError: `semantics` is not a profile of the surface.
    """
    try:
        with reading(surface) as s:
            return _lift(query, schemas, s.profile(semantics))
    except RecursionError:
        raise Unsupported(
            "the query is nested too deeply to lift; split it into CTEs",
            construct="NESTING DEPTH",
        ) from None


def _lift(query: str, schemas: Mapping[str, Any], profile: Profile) -> Lifted:
    s = _current()
    if s.null_ordering != sg.Dialect.get_or_raise(s.read).NULL_ORDERING:
        raise Unsupported(
            f"SQLGlot's {s.title} dialect no longer sorts NULLs as {s.title} does; install "
            "the SQLGlot release sverify's requirements name",
            construct="NULL ORDERING",
        )
    if s.context is not None:
        # `verify` supplies the context and refuses an input of its name; its
        # columns are non-null in every plan of the request (#3604).
        schemas = {CONTEXT: context_schema(s.context), **schemas}
    tree = parse(query, schemas)
    reads = any(t.name == CONTEXT for t in tree.find_all(sge.Table))
    with compiling() as compiler:
        lifter = _Lift(s, profile, schemas)
        rel, cols = lifter.query(tree)
        out = plan(compiler, rel, [c.shown or c.name for c in cols])
    names = [c.name for c in cols]
    if len(set(names)) != len(names):
        dup = next(n for n in names if names.count(n) > 1)
        raise Unsupported(
            f"the query has two output columns named {dup}; alias one of them",
            construct="DUPLICATE OUTPUT COLUMN",
        )
    for c in cols:
        if c.type.is_interval():
            # The model holds an interval as microseconds; DuckDB keeps its
            # months, days and microseconds apart (`INTERVAL 2 DAYS` is not
            # `48:00:00`), and the written plan returns the microseconds.
            raise SqlUnsupported(
                f"the INTERVAL output column {c.name} is not supported yet",
                issue=342,
                construct="INTERVAL",
            )
    # Every output column may be NULL, as the plan's computed values are
    # (a LEFT JOIN's right side, an aggregate of no rows, …).
    schema = ibis.schema(
        {
            c.shown or c.name: (dt.int32 if c.type.is_null() else c.type.copy(nullable=True))
            for c in cols
        }
    )
    return Lifted(
        out,
        schema,
        tuple(dict.fromkeys(lifter.differences)),
        context=s.context if reads else None,
        partial_sums={w: tuple(found) for w, found in lifter.partial_sums.items()},
    )
