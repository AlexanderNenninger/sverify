"""The lift itself (`sverify.sql_lift`): `lift`, and the `_Lift` class, which
lifts the relations (reads, joins, set operations, aggregates, windows, sorts,
limits) and each expression by its rule in `RULES`, which each area's module
fills with `register`."""

from __future__ import annotations

import copy
import dataclasses
import datetime as dt_
from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal
from typing import TYPE_CHECKING, Any

import ibis
import ibis.expr.datatypes as dt
import sqlglot as sg
import sqlglot.expressions as sge

from sverify import _decimals
from sverify._dialect import DialectDifference, difference
from sverify._enums import holds_enum, marked
from sverify._plan_read import holds_opaque
from sverify._plugins import Lifted
from sverify._unsupported import QUANTILE_OF_DECIMAL
from sverify.plan_json import (
    Json,
    SqlUnsupported,
    Unsupported,
    anchor,
    cast_json,
    column_of,
    compiling,
    decimal_literal,
    distinct_rel,
    emit_rel,
    field_ref,
    float_common,
    join_condition,
    literal,
    numbered_rel,
    plan,
    project_rel,
    range_checked,
    read_rel,
    select,
    type_json,
    values_rel,
)
from sverify.plan_json import decimal_dtype as _decimal
from sverify.plan_json import same_type as _same
from sverify.sql_lift.parse import _names_output, _shown_name, parse
from sverify.sql_lift.scopes import INPUT
from sverify.sql_lift.surface import (
    CONSTANT_FIX,
    CONTEXT,
    OVER,
    USING_KEY,
    _category,
    _current,
    _function,
    _keywords,
    _normalized,
    _shown,
    _zone_exit,
    context_schema,
    reading,
)
from sverify.sql_lift.toolkit import (
    _AGGREGATES,
    _CLAUSES,
    _HOLISTIC,
    _JOIN_ARGS,
    _JOIN_TYPES,
    _LITERAL_TYPED,
    _NO_VALUE,
    _ONLY_SELECT,
    _ORDERED,
    _PAIRED,
    _POPULATION,
    _SELECT_ARGS,
    _SOURCE_ARGS,
    _STRICT,
    AGG_RULES,
    JOIN_METHODS,
    RULES,
    SOURCES,
    Bound,
    Column,
    E,
    Range,
    _and,
    _conjuncts,
    _count,
    _digits,
    _fields,
    _find,
    _fits,
    _generated_agg,
    _is_call,
    _numeric,
    _overflow,
    _partial_sums,
    _resolved,
    _scales_exactly,
    _subqueries_below,
    _with_shared,
    fn,
    joint_range,
    null_as,
    range_of,
)
from sverify.sql_lift.windows import (
    _RANKING,
    _aggregates,
    _bool_json,
    _bound_guard,
    _count_star,
    _distribution,
    _explodes,
    _frame,
    _grouping_sets,
    _grouping_value,
    _groupings,
    _nan_corr,
    _windows,
)

if TYPE_CHECKING:
    from sverify.sql_lift.surface import Profile, Surface


def _is_all(node: sge.Expression) -> bool:
    """DuckDB's `ALL` as a sort key: `ORDER BY ALL`."""
    return isinstance(node, sge.Var) and node.name.upper() == "ALL"


#: The nodes whose rules say themselves whether their value is an ENUM: a cast's
#: type is written, and a choice of values takes its `common` type. The value of
#: any other node of an ENUM counts as one, also where the engine makes text of
#: it (`upper(s)`): a cast to VARCHAR says so (`_Lift.read`).
_TYPES_AN_ENUM = (sge.Cast, sge.Case, sge.If, sge.Coalesce, sge.Array)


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
        # How the query counts the days of a date (`Lifted.counts_days`).
        self.counts_days: set[str] = set()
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
        aggs: list[sge.Expression] = _aggregates(parts)
        groupings = _groupings(node, parts)
        bound: Bound = Bound()
        if group is None and not aggs and node.args.get("having") is not None:
            # DuckDB reads HAVING alone as one group of every row: one row,
            # also for no rows. A `count(*)` no output reads makes the
            # aggregate (#4351, L54).
            aggs = [sge.Count(this=sge.Star())]
        if group is not None or aggs:
            rel, scope, bound = self.aggregate(rel, scope, group, aggs, groupings, node.expressions)
            if (having := node.args.get("having")) is not None:
                cond = self.condition(having.this, scope, bound)
                rel = {"filter": {"input": rel, "condition": cond}}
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
            for i, o in self.sort_keys(order, node, names, by_name):
                if i is None:
                    if distinct is not None:
                        # Computed after the DISTINCT, from its output columns.
                        e = self.distinct_key(o.this, node, outs, by_name)
                    else:
                        e = self.expr(o.this, scope, aliased)
                    extra_keys.append(e)
                    i = len(outs) + len(extra_keys) - 1
                self.ordered_by(o, (outs + extra_keys)[i].type)
                desc = bool(o.args.get("desc"))
                nulls = "FIRST" if o.args.get("nulls_first") else "LAST"
                direction = f"SORT_DIRECTION_{'DESC' if desc else 'ASC'}_NULLS_{nulls}"
                keys.append({"expr": field_ref(i), "direction": direction})
        width = len(scope) + len(shared)
        if distinct is not None:
            rel = distinct_rel(select(rel, width, [e.json for e in outs]), len(outs))
            if extra_keys:
                kept = [field_ref(j) for j in range(len(outs))]
                rel = select(rel, len(outs), kept + [e.json for e in extra_keys])
        else:
            rel = select(rel, width, [e.json for e in outs + extra_keys])
        if keys:
            rel = {"sort": {"input": rel, "sorts": keys}}
        rel = self.fetch(rel, node)
        if extra_keys:
            rel = emit_rel(rel, list(range(len(outs))))
        return rel, [
            Column(None, n, e.type, w, e.gives_type, range_of(e.json, scope))
            for n, e, w in zip(names, outs, shown, strict=True)
        ]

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
        return rel, [*scope, Column(None, "", elem, range=range_of(x.json, scope))], out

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
        element = range_of(x.json, scope)
        return rel, [
            *scope,
            Column(table, _normalized(name), x.type.value_type, name, range=element),
        ]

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
                left, right = numbered_rel(left, n), numbered_rel(right, n)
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
        # Only a union has rows of the right side.
        union = isinstance(node, sge.Union)
        cols = [
            Column(
                None,
                a.name,
                t,
                a.shown,
                # A list has the first input's type (`Lifted.typed_lists`).
                declared=t.is_array() and a.declared,
                range=joint_range((a.range, *([b.range] * union))),
            )
            for a, b, t in zip(lcols, rcols, types, strict=True)
        ]
        names = [c.name for c in cols]
        # Sort keys that are not output columns are expressions over them,
        # computed after them and dropped after the sort.
        extra: list[E] = []
        if (order := node.args.get("order")) is not None:
            keys = []
            for o in order.expressions:
                i = self.output_index(o.this, names, [sge.column(nm) for nm in names])
                if i is None and 1 <= (p := _ordinal(o.this) or 0) <= n:
                    # An ordinal `qualify` left unresolved, as over duplicate
                    # names: the column at that position (#4598). SQLGlot
                    # refuses one out of range.
                    i = p - 1
                if i is None:
                    extra.append(self.expr(o.this, cols, Bound()))
                    i = n + len(extra) - 1
                self.ordered_by(o, cols[i].type if i < n else extra[i - n].type)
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

    def sort_keys(
        self, order: sge.Order, node: sge.Select, names: list[str], by_name: list[str]
    ) -> list[tuple[int | None, sge.Ordered]]:
        """Each sort key of `order` with the output column it names, or None
        for an expression. DuckDB's `ORDER BY ALL` is every output column,
        left to right, in its direction (#4351, L67)."""
        keys = order.expressions
        if any(_is_all(o.this) for o in keys):
            if len(keys) != 1:
                raise SqlUnsupported(
                    "ORDER BY ALL beside other sort keys", construct="ORDER BY ALL"
                )
            return [(i, keys[0]) for i in range(len(names))]
        out: list[tuple[int | None, sge.Ordered]] = []
        for o in keys:
            if isinstance(o.this, sge.Literal):
                # Not an ordinal: DuckDB refuses it, others sort by nothing (#4351, L38).
                raise SqlUnsupported(
                    f"ORDER BY {_shown(o.this)}: a constant that is not a column's "
                    "position sorts by nothing",
                    hint="order by a column or its position, or drop the key",
                    construct="ORDER BY",
                )
            written = o.this.meta.get("written", False)
            out.append(
                (self.output_index(o.this, by_name if written else names, node.expressions), o)
            )
        return out

    def distinct_key(
        self, key: sge.Expression, node: sge.Select, outs: list[E], by_name: list[str]
    ) -> E:
        """A sort key of a SELECT DISTINCT that is no output column, over the
        output columns: DuckDB sorts the distinct rows, so the key may read
        only them (`ORDER BY a + 1` of `SELECT DISTINCT a`, #4351, L66)."""
        exprs = [e.unalias() for e in node.expressions]
        refs = [f"__out{j}" for j in range(len(outs))]

        def output(n: sge.Expression) -> sge.Expression:
            if n in exprs:
                return sge.column(refs[exprs.index(n)])
            if isinstance(n, sge.Column) and not n.table and n.name in by_name and n.name:
                return sge.column(refs[by_name.index(n.name)])
            return n

        written = key.transform(output)
        if any(c.name not in refs or c.table for c in written.find_all(sge.Column)):
            raise Unsupported(
                f"ORDER BY {_shown(key)} of a SELECT DISTINCT must be computed from the "
                "output columns",
                construct="SELECT DISTINCT",
            )
        over = [Column(None, r, e.type) for r, e in zip(refs, outs, strict=True)]
        return self.expr(written, over, Bound())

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
            if isinstance(limit, sge.Fetch):
                # `FETCH FIRST n ROWS ONLY` keeps its count in `count`, and
                # `FETCH FIRST ROW ONLY` has none: one row (#4351, L52).
                count = limit.args.get("count")
                n = 1 if count is None else _count(count, "FETCH")
            else:
                n = _count(limit.expression, "LIMIT")
            body["countExpr"] = literal(n, dt.int64)
        return {"fetch": body}

    def from_(self, node: sge.Select) -> tuple[Json, list[Column]]:
        if node.args.get("from_") is None:
            # `SELECT 1 + 1` reads one row, of one column no name can refer
            # to (the SQL printers have no relation of no columns).
            one = values_rel(ibis.schema({"": "int32"}), [[literal(0, dt.int32)]])
            return one, [Column(None, "", dt.int32)]
        rel, scope = self.source(node.args["from_"].this)
        for join in node.args.get("joins") or []:
            # A join modifier the rules below don't read (DuckDB's NEAREST,
            # #4331) would be dropped silently.
            extra = sorted(k for k, v in join.args.items() if v and k not in _JOIN_ARGS)
            if extra:
                raise SqlUnsupported(
                    f"JOIN with {', '.join(extra)} is not supported yet", construct="JOIN"
                )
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
            if kind == "CROSS" and on is not None:
                kind = ""  # Spark's CROSS JOIN … ON is the inner join (#4331)
            if isinstance(join.this, sge.Unnest) and (
                kind == "CROSS" or (not side and not kind and on is None)
            ):
                rel, scope = self.lateral_unnest(rel, scope, join.this)
                continue
            right, cols = self.source(join.this)
            if side == "FULL":
                rel, scope = self.without_opaque(rel, scope, node)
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
            cond = join_condition(self.condition(on, scope + cols))
            rel = {"join": {"left": rel, "right": right, "expression": cond, "type": how}}
            # A semi or anti join keeps the left side's columns only.
            if kind not in ("SEMI", "ANTI"):
                scope = scope + cols
        return rel, scope

    def without_opaque(
        self, rel: Json, scope: list[Column], select: sge.Select
    ) -> tuple[Json, list[Column]]:
        """The left side of a FULL join in `select` without the columns of a type that sverify
        doesn't read, or that holds one. The join gives them NULLs for the right side's rows, and
        a plan may not unite such a column with NULLs (D67). One that `select` uses is refused by
        name."""
        opaque = [i for i, c in enumerate(scope) if holds_opaque(type_json(c.type))]
        if not opaque:
            return rel, scope
        joins = select.args.get("joins") or []
        # Not the subqueries in FROM, which read tables of their own.
        parts = [v for k, v in select.args.items() if k not in ("from_", "joins", "with_")]
        parts += [j.args.get("on") for j in joins]
        roots = [n for p in parts for n in (p if isinstance(p, list) else [p])]
        used = [n for r in roots if isinstance(r, sge.Expr) for n in r.find_all(sge.Column)]
        for c in (scope[i] for i in opaque):
            for n in used:
                if n.name == c.name and n.table in ("", c.table):
                    self.expr(n, [c])  # the dialect may refuse it for a reason of its own
                    raise SqlUnsupported(
                        f"{c.table}.{c.name} has the type {c.type.copy(nullable=True)}, which "
                        "can't be carried from the left side of a FULL JOIN",
                        hint="drop the column from this SELECT",
                        construct="FULL JOIN",
                    )
        kept = [i for i in range(len(scope)) if i not in opaque]
        return emit_rel(rel, kept), [scope[i] for i in kept]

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
        if (
            isinstance(node, sge.Table)
            and not node.meta.get(INPUT)
            and not node.args.get("db")
            and node.name in self.ctes
        ):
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
                Column(alias, _normalized(c), t, c, declared=not t.is_array(), range=Range.SOME)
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
        rel = range_checked(rel, (self.guards.get(id(w)) for w in wins))
        cols = scope + [Column(None, "", e.type, range=range_of(e.json, scope)) for e in pre]
        bound = Bound(bound, grouped=bound.grouped)
        for w, (js, value) in zip(wins, funcs, strict=True):
            refs = []
            for j, t in js:
                refs.append(field_ref(len(cols)))
                cols.append(Column(None, "", t, range=range_of(j, cols)))
            bound[w] = value(refs)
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
                sql=_shown(f),
            )

        def arg(n: sge.Expression) -> E:
            return self.operand(n, scope, bound)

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
                sql=_shown(f),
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
                sql=_shown(f),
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
            self.enum_order(o, k.type)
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
        both = [Column("__outer", f"c{i}", c.type, range=c.range) for i, c in enumerate(scope)] + [
            Column("__inner", f"c{j}", c.type, range=c.range) for j, c in enumerate(inner)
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
        return right, join_condition(self.condition(_and(corr), both)), negated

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
        rel, over = _subqueries_below(
            rel, len(scope), [*(g.json for g in groups), *(m for m, _ in parts)]
        )
        n = len(groups)
        groups = [dataclasses.replace(g, json=j) for g, j in zip(groups, over[:n], strict=True)]
        parts = [(j, t) for j, (_, t) in zip(over[n:], parts, strict=True)]
        if not keys and not parts:
            # The model's aggregate without keys needs a measure (#4351, L55).
            raise SqlUnsupported(
                "GROUP BY () without an aggregate is not supported yet",
                hint="add an aggregate such as count(*), or drop the GROUP BY",
                construct="GROUP BY",
            )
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
            {
                k: E(field_ref(i), types[i], midnight=g.midnight, declared=g.gives_type)
                for i, (k, g) in enumerate(zip(keys, groups, strict=True))
            },
            grouped=True,
        )
        j = len(keys)
        for a, (ms, finish) in zip(aggs, measures, strict=True):
            bound[a] = finish([field_ref(j + i) for i in range(len(ms))])
            j += len(ms)
        for g in groupings:
            bound[g] = E(field_ref(j), dt.int64)
            j += 1
        ranges = [range_of(j, scope) for j in (*(g.json for g in groups), *(m for m, _ in parts))]
        ranges += [Range.NONE] * len(groupings)
        cols = [
            Column(None, f"_{i}", t, range=r)
            for i, (t, r) in enumerate(zip(types, ranges, strict=True))
        ]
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
            # Spark's `count(a, b)` counts the rows where all are non-NULL (#4332).
            if more or node.args.get("count") is not None:
                raise SqlUnsupported(
                    f"{_shown(node)} takes one argument",
                    hint="count(*) FILTER (WHERE a IS NOT NULL AND b IS NOT NULL)"
                    if isinstance(node, sge.Count)
                    else "call it with one argument",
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
                self.ordered_by(node, t)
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
            self.signature(node, [a.type for a in args], out, over=over)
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
            # A frame's order is not any order, so the guard refuses partial sums
            # over a window. Spark's gate refuses a `sum` or `avg` over a window
            # of anything but doubles first (`signature`, ruling 481 K3a), which
            # have none, so no dialect reaches it today.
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
            by = self.expr(o.this, scope, bound)
            self.enum_order(o, by.type)
            key = by.json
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
            if len(arg.expressions) != 1:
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
        if name == "quantile_disc":
            self.enum_order(node, t)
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
                by = self.expr(o.this, scope, bound)
                self.enum_order(o, by.type)
                key = by.json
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
            by = self.expr(node.expression, scope, bound)
            self.enum_order(node, by.type)
            if "selection" not in by.json:
                raise SqlUnsupported(
                    f"{_shown(node)} orders by a column only",
                    "order by a column: compute the expression in an earlier select",
                    construct=_function(node),
                )
            args.append(by.json)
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
        if (key := self._own_column(node, scope, bound)) is not None:
            return key
        rule = self.surface.translations.get(type(node)) or RULES.get(type(node))
        if rule is None:
            raise SqlUnsupported(
                f"{_shown(node)} is not supported yet",
                construct=_category(node),
                sql=_shown(node),
            )
        operands: list[Any] = []

        def sub(n: sge.Expression) -> E:
            e = self.operand(n, scope, bound)
            operands.append(e.type)
            return e

        try:
            return self.read(rule(self, node, sub, scope), node, operands)
        except Unsupported as e:
            if e.sql is None:  # the innermost node being read is the fragment (#700)
                e.sql = _shown(node)
            raise

    def _own_column(
        self,
        node: sge.Expression,
        scope: list[Column],
        bound: Mapping[sge.Expression, E] | None,
    ) -> E | None:
        """The one column a USING key is read from (`USING_KEY`); None for any
        other node, and where the joined columns have one type and the dialect
        reads their `COALESCE`: it stays, so a stored node keeps its plan's
        form."""
        at = node.meta.get(USING_KEY)
        if at is None or len(at) != 1:
            return None
        es = [self.expr(c, scope, bound) for c in (node.this, *node.args["expressions"])]
        types, values = [e.type for e in es], self.surface.values
        if all(_same(t, types[0]) for t in types) and (
            values is None or values(type(node).__name__, types, types[0])
        ):
            return None
        return es[at[0]]

    def operand(
        self,
        node: sge.Expression,
        scope: list[Column],
        bound: Mapping[sge.Expression, E] | None = None,
    ) -> E:
        """`node` as an operand of a function or operator: a date at midnight
        (`E.midnight`) as the timestamp it stands for, so no rule reads it as
        a DATE (#4334, #4335)."""
        e = self.expr(node, scope, bound)
        return self.timestamp_of(e) if e.midnight else e

    def read(self, e: E, node: sge.Expression, operands: Sequence[Any]) -> E:
        """`e`, the value of `node` of operands of the types `operands`, where
        the dialect reads the construct at that signature (`Surface.values`)."""
        if not isinstance(node, _TYPES_AN_ENUM) and any(map(holds_enum, operands)):
            e = dataclasses.replace(e, type=marked(e.type))
        values = self.surface.values
        if values is not None and not values(type(node).__name__, operands, e.type):
            took = " and ".join(dict.fromkeys(str(t) for t in operands))
            raise SqlUnsupported(
                f"{_shown(node)} gives {e.type}"
                + (f" from {took}" if took else "")
                + f", which is not read in {self.surface.title} SQL yet",
                issue=self.surface.issue,
                construct=_category(node),
                sql=_shown(node),
            )
        return e

    def signature(
        self, node: sge.Expression, operands: Sequence[Any], result: Any, *, over: bool = False
    ) -> None:
        """Refuse an aggregate `node` of operands of the types `operands` and a `result`,
        where the dialect does not read it at that signature (`Surface.values`),
        `over` a window as the construct its class name and `OVER`."""
        values = self.surface.values
        construct = type(node).__name__ + (OVER if over else "")
        if values is not None and not values(construct, operands, result):
            where = " over a window" if over else ""
            raise SqlUnsupported(
                f"{_shown(node)}{where} of {', '.join(map(str, operands))} is not read in "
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
                hint="give the column a type: CAST(NULL AS …)" if t.is_null() else None,
                issue=self.surface.issue,
                construct=_category(node),
            )

    def ordered_by(self, node: sge.Expression, *types: Any) -> None:
        """Refuse an order of values of `types`, `node`'s, that the dialect's
        facts do not state (`Surface.orders`), and one of ENUMs."""
        for t in types:
            if self.surface.orders is not None and not self.surface.orders(t):
                raise SqlUnsupported(
                    f"{_shown(node)} orders {t} values, an order {self.surface.title} SQL is not "
                    "read with yet",
                    issue=self.surface.issue,
                    construct=_category(node),
                )
        self.enum_order(node, *types)

    def enum_order(self, node: sge.Expression, *types: Any) -> None:
        """Refuse an order of values of `types`, `node`'s, that are all ENUMs or
        NULL: the engine takes the ENUM's own (#5377). Beside text, it compares
        the text."""
        typed = [t for t in types if not t.is_null()]
        if typed and all(map(holds_enum, typed)):
            raise SqlUnsupported(
                f"{_shown(node)} orders an ENUM, which {self.surface.title} does by its values' "
                "positions and the plan by their text; this is not supported",
                hint="cast it to VARCHAR for the text's order, or write its own as a number: "
                "CASE s WHEN …",
                issue=5377,
                construct="ENUM",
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
        c = scope[found[0]]
        return E(field_ref(found[0]), c.type, declared=c.declared)

    def to(self, e: E, t: Any, *, written: bool = False) -> E:
        """`e` as a `t`: a constant as a literal of `t`, else a cast. Once
        typed, an integer literal is no longer one for `common`:
        `CAST(100 AS INTEGER)` is an INTEGER next to a TINYINT. A `written`
        `CAST` is not a conversion the dialect makes by itself, so
        `Surface.coerces` doesn't read it; `Surface.values` reads its
        signature."""
        if _same(e.type, t):
            if holds_enum(e.type):
                return dataclasses.replace(e, type=t)  # an ENUM as text, or as it is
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
                    # DuckDB casts `x` as `x * 10^s` in doubles, so only where
                    # that product is exact too: 0.5 as a DECIMAL(38, 37) is
                    # 0.49999999999999997… (#4351), and 1e23 has no DECIMAL(23, 0) (#5502).
                    exact = not e.type.is_floating() or _scales_exactly(v, t)
                    v = Decimal(v) if exact else None
                elif t.is_integer() and isinstance(v, Decimal):
                    v = None if v != v.to_integral_value() else int(v)
                elif t.is_timestamp() and type(v) is dt_.date:
                    v = dt_.datetime.combine(v, dt_.time())
            # A constant becomes a literal of `t` only where it fits; else
            # the cast is written, which raises where DuckDB's does.
            if (v is not None and _fits(v, t)) or e.value is None:
                return E(literal(v, t), t, v)
        if e.type.is_null():
            null = null_as(e.json, t)
            return E(null, t, None if "literal" in null else e.value)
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
            if (floating := float_common(ts)) is not None:
                return floating
            if any(t.is_decimal() for t in ts):
                p, s = _decimals.common(_digits(t) for t in ts)
                return _decimal(p + int(sum_digits), s)
            return self._integer_common(es, what)
        first = ts[0]
        if all(_same(t, first) for t in ts):
            # An ENUM beside text is text (#5377).
            text = next((t for t in ts if not holds_enum(t)), first)
            return text.copy(nullable=True)
        if any(t.is_timestamp() and t.timezone is not None for t in ts):
            # DuckDB brings the other side to a TIMESTAMPTZ in the session's zone (D53).
            raise SqlUnsupported(
                f"{what} of a timestamp with a time zone and another type follows the session "
                f"time zone in {self.surface.title}; "
                + _zone_exit("convert with x AT TIME ZONE 'UTC'"),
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


# --------------------------------------------------------------------------
# Entry point


def _ordinal(key: sge.Expression) -> int | None:
    """The position an integer literal sort key names, or None."""
    if isinstance(key, sge.Literal) and not key.is_string and key.this.isdigit():
        return int(key.this)
    return None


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
    reads = any(t.name == _normalized(CONTEXT) for t in tree.find_all(sge.Table))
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
        typed_lists=frozenset(c.shown or c.name for c in cols if c.type.is_array() and c.declared),
        counts_days=frozenset(lifter.counts_days),
    )
