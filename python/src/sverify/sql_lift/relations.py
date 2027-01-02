"""The lift's rules of relations: subqueries in expressions (scalar and
EXISTS), `VALUES` in FROM, `UNPIVOT` and `ASOF` joins."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

import ibis
import ibis.expr.datatypes as dt
import sqlglot.expressions as sge
from sqlglot.transforms import eliminate_qualify

from sverify.plan_json import (
    SERIES_ROWS,
    Json,
    SqlUnsupported,
    Unsupported,
    asof_rel,
    literal,
    series,
    values_rel,
)
from sverify.sql_lift._base import _is_all, _Lift
from sverify.sql_lift.casts import check_precision
from sverify.sql_lift.parse import star_names
from sverify.sql_lift.surface import PARSE_SCHEMAS, _normalized, _shown, _sql
from sverify.sql_lift.temporal import read_temporal
from sverify.sql_lift.toolkit import (
    JOIN_METHODS,
    PARSE_REWRITES,
    SOURCES,
    Bound,
    Column,
    E,
    Sub,
    joint_range,
    range_of,
    register,
)
from sverify.sql_lift.windows import _own


def _scalar_subquery(lf: _Lift, node: sge.Subquery, sub: Sub, scope: list[Column]) -> E:
    # At most one row, which the checker must prove (an aggregate without
    # groups, LIMIT 1); no row is NULL.
    rel, cols = lf.nested(node.this, scope)
    if len(cols) != 1:
        raise SqlUnsupported(
            "a scalar subquery must return one column", construct="SCALAR SUBQUERY"
        )
    return E({"subquery": {"scalar": {"input": rel}}}, cols[0].type.copy(nullable=True))


def _exists(lf: _Lift, node: sge.Exists, sub: Sub, scope: list[Column]) -> E:
    rel, _ = lf.nested(node.this, scope)
    exists_ = {"predicateOp": "PREDICATE_OP_EXISTS", "tuples": rel}
    return E({"subquery": {"setPredicate": exists_}}, dt.boolean)


register(
    {
        sge.Subquery: _scalar_subquery,
        sge.Exists: _exists,
    }
)


# --------------------------------------------------------------------------
# Relations (#803, #804, #805)


def _values(lf: _Lift, node: sge.Values) -> tuple[Json, list[Column]]:
    """`(VALUES (1, 'a'), (2, 'b')) v(k, s)` in FROM (#803): a virtual table of
    constants, each column at the common type of its rows as DuckDB types it
    (`(1), (2.5)` is a `DECIMAL(11, 1)`), named `col0`, `col1`, … unless the
    alias names them."""
    rows = [list(r.expressions) if isinstance(r, sge.Tuple) else [r] for r in node.expressions]
    if not rows or len({len(r) for r in rows}) != 1:
        raise SqlUnsupported(
            f"{_shown(node)}: every row of VALUES needs the same number of values",
            construct="VALUES",
        )
    cells = [[lf.expr(c, [], Bound()) for c in r] for r in rows]
    for c in (c for r in cells for c in r):
        if not c.constant:
            raise SqlUnsupported(
                f"{_shown(node)}: VALUES of computed values is not supported yet",
                construct="VALUES",
            )
    width = len(rows[0])
    types = []
    for i in range(width):
        column = [r[i] for r in cells]
        t = (
            dt.int32
            if all(c.type.is_null() for c in column)
            else lf.common(column, "a column of VALUES")
        )
        types.append(t.copy(nullable=True))
    alias = node.args.get("alias")
    given = [c.name for c in alias.columns] if alias is not None else []
    if len(given) > width:
        raise SqlUnsupported(
            f"{_shown(node)} names {len(given)} columns of {width}; name at most {width}",
            construct="VALUES",
        )
    names = [_normalized(n) for n in given] + [f"col{i}" for i in range(len(given), width)]
    out = [[literal(lf.to(c, t).value, t) for c, t in zip(r, types, strict=True)] for r in cells]
    schema = ibis.schema(dict(zip(names, types, strict=True)))
    table = alias.name if alias is not None and alias.name else None
    shown = [c.meta.get("shown") for c in alias.columns] if alias is not None else []
    shown += [None] * (width - len(shown))
    ranges = [joint_range(range_of(v, ()) for v in column) for column in zip(*out, strict=True)]
    cols = [
        Column(table, n, t, w, declared=not t.is_array(), range=r)
        for n, t, w, r in zip(names, types, shown, ranges, strict=True)
    ]
    return values_rel(schema, out), cols


def _values_names(tree: sge.Expr) -> sge.Expr:
    """DuckDB names the columns of `VALUES` an alias's column list leaves out
    `col0`, `col1`, … by their position; SQLGlot needs the names to resolve
    them, and expanded a `*` to the listed ones alone (#5331)."""
    for v in tree.find_all(sge.Values):
        alias = v.args.get("alias")
        rows = v.expressions
        if not rows:
            continue
        width = len(rows[0].expressions) if isinstance(rows[0], sge.Tuple) else 1
        listed = alias.columns if alias is not None else []
        if len(listed) >= width:
            continue
        alias = alias or sge.TableAlias(this=sge.to_identifier("valueslist"))
        unnamed = [sge.to_identifier(f"col{i}") for i in range(len(listed), width)]
        alias.set("columns", [*listed, *unnamed])
        v.set("alias", alias)
    return tree


def _encloses(node: sge.Expr, cte: sge.CTE) -> bool:
    """`cte` is in the `WITH` of a select around `node`, so `node` reads it.
    Not inside `cte`'s own body: there its name is the outer table's."""
    up = node.parent
    while up is not None:
        if up is cte:
            return False
        w = up.args.get("with_")
        if isinstance(w, sge.With) and any(c is cte for c in w.expressions):
            return True
        up = up.parent
    return False


def _declared_names(
    tree: sge.Expr, src: sge.Expr, seen: frozenset[int] = frozenset()
) -> list[tuple[str, bool]] | None:
    """`_own_names`, renamed by `src`'s column list (`t AS s(x, y)`), which
    may name only the first columns."""
    return _renamed(_own_names(tree, src, seen), src.alias_column_names)


def _renamed(
    names: list[tuple[str, bool]] | None, listed: Sequence[str]
) -> list[tuple[str, bool]] | None:
    return None if names is None else [(n, True) for n in listed] + names[len(listed) :]


def _own_names(
    tree: sge.Expr, src: sge.Expr, seen: frozenset[int]
) -> list[tuple[str, bool]] | None:
    """The column names `src` declares, each with whether its spelling is read
    here: an input table's schema, a CTE's column list, or its or a subquery's selects
    (`_select_name`). None where the names can't be read at all
    (a `*`, an unknown table, a `WITH RECURSIVE`, a CTE read again on the way
    (`seen`), a CTE name in scope twice, or a CTE of the name out of scope
    that isn't the one being read: DuckDB takes the innermost in scope)."""
    listed: Sequence[str] = ()
    if isinstance(src, sge.Subquery):
        inner = src.this
    elif isinstance(src, sge.Table) and not src.args.get("db"):
        if any(w.args.get("recursive") for w in tree.find_all(sge.With)):
            return None
        ctes = [c for c in tree.find_all(sge.CTE) if c.alias.lower() == src.name.lower()]
        scope = [c for c in ctes if _encloses(src, c)]
        if len(scope) > 1 or any(id(c) in seen for c in scope):
            return None
        if scope:
            inner, seen = scope[0].this, seen | {id(scope[0])}
            listed = scope[0].alias_column_names
        elif any(all(n is not src for n in c.this.walk()) for c in ctes):
            return None  # a CTE of this name elsewhere, out of scope
        else:
            schemas = PARSE_SCHEMAS.get() or {}
            found = [v for k, v in schemas.items() if k.lower() == src.name.lower()]
            if len(found) != 1:
                return None
            return [(n, True) for n in getattr(found[0], "names", None) or found[0]]
    else:
        return None
    if not isinstance(inner, sge.Select) or any(
        isinstance(e, sge.Star) or (isinstance(e, sge.Column) and e.is_star)
        for e in inner.expressions
    ):
        return None
    return _renamed([_select_name(tree, inner, e, seen) for e in inner.expressions], listed)


def _select_name(
    tree: sge.Expr, select: sge.Select, e: sge.Expr, seen: frozenset[int]
) -> tuple[str, bool]:
    """A select's output name, and whether its spelling is read: an alias as
    written, or a column of the select's one source (a table or a CTE in
    scope, no join) as that source declares it, as DuckDB spells it."""
    if isinstance(e, sge.Alias):
        return e.alias, True
    src = select.args.get("from_")
    src = src.this if isinstance(src, sge.From) else None
    if not isinstance(e, sge.Column) or select.args.get("joins") or not isinstance(src, sge.Table):
        return e.alias_or_name, False
    if e.table and e.table.lower() != src.alias_or_name.lower():
        return e.alias_or_name, False
    names = _declared_names(tree, src, seen)
    found = [(d, ok) for d, ok in names or [] if d.lower() == e.name.lower()]
    return found[0] if len(found) == 1 else (e.name, False)


def _unpivot(tree: sge.Expr) -> sge.Expr:
    """`src UNPIVOT [INCLUDE NULLS] (v FOR k IN (a, b AS 'x'))` (#804) as the
    `UNION ALL` it means: one branch per column, `SELECT * EXCLUDE (a, b),
    'a' AS k, a AS v FROM src WHERE a IS NOT NULL`. The set operation casts
    the values to their common type, as DuckDB does.

    An unlabelled column's row is named as `src` declares the column, not as
    the `IN` list spells it: DuckDB resolves names without case, and names the
    row by the declaration (#4076). Where the declaration can't be read (a
    `*`, a column selected over a join, a CTE name used twice or out of
    scope), or matches the name more than once, an unlabelled column is
    refused."""

    def node(n: sge.Expr) -> sge.Expr:
        pivots = n.args.get("pivots") if isinstance(n, sge.Table | sge.Subquery) else None
        if not pivots:
            return n
        if len(pivots) != 1 or not pivots[0].args.get("unpivot"):
            return n  # PIVOT: refused as before
        p = pivots[0]
        values, fields = p.expressions, p.args.get("fields") or []
        if len(values) != 1 or len(fields) != 1 or not isinstance(fields[0], sge.In):
            raise SqlUnsupported(
                "UNPIVOT of several value columns is not supported yet", construct="UNPIVOT"
            )
        if any(p.args.get(k) for k in ("group", "columns", "default_on_null")):
            raise SqlUnsupported(f"{_shown(p)} is not supported yet", construct="UNPIVOT")
        value, name = values[0].name, fields[0].this.name
        cols: list[tuple[sge.Expression, str]] = []
        for c in fields[0].expressions:
            label = c.args.get("alias") if isinstance(c, sge.PivotAlias) else None
            col = c.this if isinstance(c, sge.PivotAlias) else c
            if not isinstance(col, sge.Column):
                raise Unsupported(
                    f"UNPIVOT of {_shown(col)} is not supported; only columns", construct="UNPIVOT"
                )
            if isinstance(label, sge.Expression):
                text = label.name
            else:
                names = _declared_names(tree, n)
                found = [(d, ok) for d, ok in names or [] if d.lower() == col.name.lower()]
                if len(found) != 1 or not found[0][1]:
                    raise SqlUnsupported(
                        f"UNPIVOT of {col.name}: the row's name is the column's name as its "
                        "input declares it, which cannot be read here",
                        hint=f"label the column: IN ({col.name} AS '{col.name}')",
                        construct="UNPIVOT",
                    )
                text = found[0][0]
            cols.append((col, text))
        src = n.copy()
        src.set("pivots", None)
        own = src.args.get("alias")
        alias = p.args.get("alias") or (own and sge.TableAlias(this=own.this))
        # A column list renames the source's columns, not the output's (#4351).
        renames = own if own is not None and own.columns else None
        if isinstance(src, sge.Subquery):
            src = src.this
        else:
            src.set("alias", renames)
        branches = []
        for col, text in cols:
            star = sge.Star(except_=[sge.column(c.name) for c, _ in cols])
            sel = sge.select(
                star,
                sge.alias_(sge.Literal.string(text), name),
                sge.alias_(sge.column(col.name), value),
            ).from_(
                sge.Subquery(
                    this=src.copy(), alias=renames or sge.TableAlias(this=sge.to_identifier("_u"))
                )
                if not isinstance(src, sge.Table)
                else src.copy()
            )
            if not p.args.get("include_nulls"):
                sel = sel.where(
                    sge.Not(this=sge.Is(this=sge.column(col.name), expression=sge.Null()))
                )
            branches.append(sel)
        union: sge.Expression = branches[0]
        for b in branches[1:]:
            union = sge.Union(this=union, expression=b, distinct=False)
        return sge.Subquery(
            this=union, alias=alias or sge.TableAlias(this=sge.to_identifier("unpivot"))
        )

    return tree.transform(node, copy=False)


def _bare_item(x: sge.Expression) -> bool:
    """Is `x` a select item by itself, aliased or not?"""
    up = x.parent.parent if isinstance(x.parent, sge.Alias) else x.parent
    return isinstance(up, sge.Select) and x.arg_key in ("this", "expressions")


def _unnest_columns(tree: sge.Expr) -> sge.Expr:
    """`SELECT id, unnest(['a', 'b']) AS k, unnest([a, b]) AS v FROM t`
    (#804, dbt's and Ibis's unpivot): `UNNEST`s of lists written out, of one
    length `n`, side by side, as the `UNION ALL` of `n` copies of the SELECT,
    the `i`-th reading each list's `i`-th element. A NULL element stays a
    row, as in DuckDB."""

    def node(n: sge.Expr) -> sge.Expr:
        if not isinstance(n, sge.Select):
            return n
        explodes = _own(n.expressions, sge.Explode)
        if not explodes or not all(isinstance(x.this, sge.Array) for x in explodes):
            return n
        if any(x.args.get("expressions") for x in explodes):
            return n
        sizes = {len(x.this.expressions) for x in explodes}
        computed = any(
            not isinstance(e, sge.Literal | sge.Null | sge.Neg)
            for x in explodes
            for e in x.this.expressions
        )
        if len(sizes) != 1 or (len(explodes) == 1 and not computed):
            return n  # one list of constants: `Rel.unnest`, as before
        if any(
            n.args.get(k)
            for k in (
                "group",
                "having",
                "order",
                "limit",
                "offset",
                "distinct",
                "qualify",
                "windows",
            )
        ):
            raise Unsupported(
                "UNNEST of lists written out, next to GROUP BY, ORDER BY, LIMIT or DISTINCT, "
                "is not supported yet; unpivot in a subquery",
                construct="UNNEST",
            )
        (size,) = sizes
        if size == 0:
            raise SqlUnsupported("UNNEST of an empty list is not supported", construct="UNNEST")
        branches = []
        for i in range(size):
            b = n.copy()
            for x in _own(b.expressions, sge.Explode):
                e = x.this.expressions[i].copy()
                if not _bare_item(x):
                    # Read inside an expression, the element has the list's
                    # type, to which DuckDB casts every element: in
                    # `[a, 0::DOUBLE]`, `a` is a DOUBLE (#4598). A bare item
                    # gets it from the UNION. A bracket's index is less 1 (SG-16).
                    e = sge.Bracket(this=x.this.copy(), expressions=[sge.Literal.number(i)])
                x.replace(e)
            branches.append(b)
        out: sge.Expression = branches[0]
        for b in branches[1:]:
            out = sge.Union(this=out, expression=b, distinct=False)
        return out

    return tree.transform(node, copy=False)


def _asof(lf: _Lift, rel: Json, scope: list[Column], join: sge.Join) -> tuple[Json, list[Column]]:
    """`l ASOF [LEFT] JOIN r ON l.k = r.k AND l.t >= r.t` (#805): each left
    row with the one right row of the ON's equalities whose `r.t` is the
    greatest at or before `l.t` (`>=`, `>`; the least at or after for `<=`,
    `<`), as `asof_rel` writes it. Right rows
    that tie on `r.t` leave the match to the engine: the plan is not
    deterministic, and a run that must be reproducible (`reproducible=`)
    refuses it as it does for `ROW_NUMBER`. That DuckDB's operator returns a
    row this shape allows is the fact `duckdb-asof-join`, which the writer's
    native ASOF JOIN rests on too (#1447)."""
    side, kind = (join.side or "").upper(), (join.kind or "").upper()
    if kind or side not in ("", "LEFT"):
        raise SqlUnsupported(
            f"ASOF {side} {kind} JOIN is not supported; only ASOF [LEFT] JOIN",
            construct="ASOF JOIN",
        )
    on = join.args.get("on")
    if on is None or join.args.get("using"):
        raise SqlUnsupported(
            "ASOF JOIN needs an ON condition (USING is not supported yet)", construct="ASOF JOIN"
        )
    right, cols = lf.source(join.this)
    n, m = len(scope), len(cols)
    left_names = {(c.table, c.name) for c in scope}

    def is_right(e: sge.Expression) -> bool | None:
        refs = {(c.table, c.name) for c in e.find_all(sge.Column)}
        if not refs:
            return None
        if all((t, c) not in left_names for t, c in refs):
            return True
        if all((t, c) in left_names for t, c in refs):
            return False
        return None

    conjuncts = list(on.flatten()) if isinstance(on, sge.And) else [on]
    ineqs = [c for c in conjuncts if isinstance(c, sge.GTE | sge.GT | sge.LTE | sge.LT)]
    if len(ineqs) != 1:
        raise SqlUnsupported(
            "ASOF JOIN needs exactly one of >=, >, <= and < in its ON", construct="ASOF JOIN"
        )
    ineq = ineqs[0]
    lhs, rhs = is_right(ineq.this), is_right(ineq.expression)
    if {lhs, rhs} != {True, False}:
        raise SqlUnsupported(
            f"ASOF JOIN: {_shown(ineq)} must compare a left and a right expression",
            construct="ASOF JOIN",
        )
    # Is the right side's time at or before the left's (keep the latest)?
    right_below = isinstance(ineq, sge.GTE | sge.GT) == (rhs is True)
    right_time = ineq.expression if rhs else ineq.this
    number = Column(None, "\x00asof_row", dt.int64)
    joined_scope = scope + [number] + cols
    cond = lf.condition(on, joined_scope)
    time = lf.expr(right_time, joined_scope, Bound()).json
    out = asof_rel(rel, n, right, m, cond, time, latest=right_below, outer=side == "LEFT")
    return out, scope + cols


_STEP_UNITS = {
    "WEEK": timedelta(weeks=1),
    "DAY": timedelta(days=1),
    "HOUR": timedelta(hours=1),
    "MINUTE": timedelta(minutes=1),
    "SECOND": timedelta(seconds=1),
}


def _constant(node: sge.Expr) -> int | datetime | None:
    """A constant bound of a series: an integer literal, or a string literal
    cast to DATE or TIMESTAMP (`DATE '2024-01-01'`); None for anything else."""
    while isinstance(node, sge.Paren):
        node = node.this
    if isinstance(node, sge.Neg):
        inner = _constant(node.this)
        return -inner if isinstance(inner, int) else None
    if isinstance(node, sge.Literal) and not node.is_string and node.name.isdigit():
        return int(node.name)
    if isinstance(node, sge.Cast) and isinstance(node.this, sge.Literal) and node.this.is_string:
        kind = node.to.this
        check_precision(node.to)
        if kind == sge.DataType.Type.DATE:
            v = read_temporal(node.this.name, dt.date, None)
            return datetime.combine(v, datetime.min.time())
        if kind in (sge.DataType.Type.TIMESTAMP, sge.DataType.Type.TIMESTAMPNTZ):
            return read_temporal(node.this.name, dt.timestamp, None)
    return None


def _ascending(step: Any) -> bool:
    return bool(step > (timedelta(0) if isinstance(step, timedelta) else 0))


def _series(tree: sge.Expr) -> sge.Expr:
    """`range(a, b[, step])` and `generate_series(a, b[, step])` in FROM with
    constant bounds (#321) as the `VALUES` they list, one row per value: the
    usual date spine. `range` excludes `b`, `generate_series` includes it. Over
    dates DuckDB's values are timestamps. Bounds that depend on the data are
    refused: the relation's size would depend on it."""

    def node(n: sge.Expr) -> sge.Expr:
        if isinstance(n, sge.Table) and isinstance(n.this, sge.GenerateSeries):
            listed = n.this
        elif (
            isinstance(n, sge.Unnest)
            and len(n.expressions) == 1
            and isinstance(n.expressions[0], sge.GenerateSeries)
            and not n.args.get("offset")
        ):
            listed = n.expressions[0]  # FROM UNNEST(generate_series(…)) AS t(d)
        else:
            return n
        name = "range" if listed.args.get("is_end_exclusive") else "generate_series"
        if n.args.get("joins"):
            # FROM-first joins hang on the first table (as `source` refuses for
            # a table); the VALUES below would drop them (#4598).
            raise SqlUnsupported(
                f"FROM {name}(…) with joins is not supported yet",
                hint="write SELECT … FROM first, or join the series in a subquery",
                construct="FROM",
            )
        start, end = _constant(listed.args["start"]), _constant(listed.args["end"])
        step_node = listed.args.get("step")
        if start is None or end is None:
            raise SqlUnsupported(
                f"{name} with bounds that depend on the data is not supported",
                hint="write constant bounds: the relation's size cannot depend on the data",
                issue=321,
                construct=f"function {name}",
            )
        temporal = isinstance(start, datetime)
        if temporal != isinstance(end, datetime):
            raise SqlUnsupported(
                f"{name} of an integer and a date or timestamp is not supported",
                construct=f"function {name}",
            )
        step: Any
        if step_node is None:
            if temporal:
                # DuckDB: "No function matches" `range(DATE, DATE)`; it wants an INTERVAL.
                raise SqlUnsupported(
                    f"{name} of dates or timestamps needs an INTERVAL step in DuckDB",
                    hint="add the step, for example INTERVAL 1 DAY",
                    construct=f"function {name}",
                )
            step = 1
        elif isinstance(step_node, sge.Interval):
            unit = step_node.args.get("unit")
            count = step_node.this
            if not (temporal and unit is not None and unit.name.upper() in _STEP_UNITS) or not (
                isinstance(count, sge.Literal) and count.name.isdigit()
            ):
                raise SqlUnsupported(
                    f"{name} with the step {_sql(step_node)} is not supported",
                    hint="use a step of whole weeks, days, hours, minutes or seconds",
                    issue=321,
                    construct=f"function {name}",
                )
            step = _STEP_UNITS[unit.name.upper()] * int(count.name)
        else:
            step = _constant(step_node)
            if not isinstance(step, int) or temporal:
                raise SqlUnsupported(
                    f"{name} with the step {_sql(step_node)} is not supported",
                    construct=f"function {name}",
                )
        if not step:
            raise SqlUnsupported(
                f"{name} with a step of 0 raises in DuckDB", construct=f"function {name}"
            )
        values = series(
            start,
            end,
            lambda at: at + step,
            forward=_ascending(step),
            closed=not listed.args.get("is_end_exclusive"),
        )
        if values is None:
            raise SqlUnsupported(
                f"{name} lists more than {SERIES_ROWS} rows, which is not supported",
                issue=321,
                construct=f"function {name}",
            )
        if not values:
            raise SqlUnsupported(
                f"{name} lists no rows, which is not supported yet",
                issue=321,
                construct=f"function {name}",
            )
        # The type built once: building it per cell was a third of the lift.
        to = sge.DataType.build("TIMESTAMP" if temporal else "BIGINT")
        cells = [
            sge.Cast(
                this=sge.Literal.string(v.isoformat(sep=" "))
                if temporal
                else sge.Literal.number(v),
                to=to.copy(),
            )
            for v in values
        ]
        alias = n.args.get("alias") or sge.TableAlias(this=sge.to_identifier(name))
        if not alias.columns:
            alias.set("columns", [sge.to_identifier(name)])
        return sge.Values(expressions=[sge.Tuple(expressions=[c]) for c in cells], alias=alias)

    return tree.transform(node, copy=False)


SOURCES[sge.Values] = _values
JOIN_METHODS["ASOF"] = _asof


def _group_all(tree: sge.Expr) -> sge.Expr:
    """`GROUP BY ALL` (#1991): DuckDB groups by the select items that hold no
    aggregate and read a column of the query; none left is one group for the
    whole input. A constant is no key (#4351, L16: `SELECT 1, count(*)` keeps
    its row on an empty input), and an item whose only columns are a
    subquery's is refused, since a correlated one is a key. Only the SELECT's
    own aggregates count: a subquery's `max` leaves its item a key. With no
    key and no aggregate the engines differ (DuckDB keeps every row, Spark
    makes one group), so that is refused. A select item with a window
    function is refused: DuckDB's reading of it is not probed."""
    for sel in list(tree.find_all(sge.Select)):
        group = sel.args.get("group")
        if group is None or not group.args.get("all"):
            continue
        keys: list[sge.Expr] = []
        aggregated = False
        for item in sel.expressions:
            if _own([item], sge.Window):
                raise SqlUnsupported(
                    "GROUP BY ALL with a window function in the SELECT", construct="GROUP BY ALL"
                )
            if any(isinstance(f, sge.AggFunc) for f in _own([item], sge.Expression)):
                aggregated = True
                continue
            if isinstance(item, sge.Star) or _own([item], sge.Column):
                keys.append(item.unalias().copy())
            elif item.find(sge.Subquery):
                raise SqlUnsupported(
                    "GROUP BY ALL with a subquery in the SELECT",
                    hint="write the grouping keys in GROUP BY instead",
                    construct="GROUP BY ALL",
                )
        if not keys and not aggregated:
            raise SqlUnsupported(
                "GROUP BY ALL with neither a column nor an aggregate in the SELECT",
                hint="drop GROUP BY ALL to keep every row, or add an aggregate such as count(*)",
                construct="GROUP BY ALL",
            )
        sel.set("group", sge.Group(expressions=keys) if keys else None)
    return tree


_QUALIFY_COLUMN = "_sverify_qualify"
#: The start of the names `_name_inputs` gives, which `_qualify` renames as it does `_w`.
_QUALIFY_INPUT = "_w_in"


def _qualify(tree: sge.Expr) -> sge.Expr:
    """`QUALIFY` (#319) as the filter of a subquery over the window columns
    (SQLGlot's `eliminate_qualify`, the form its dialects without QUALIFY
    print). The columns it adds (`_w`, `_w_2`, …) are renamed so no table's
    column collides, and a star of the outer select leaves them out. DISTINCT,
    ORDER BY, LIMIT and OFFSET move to the outer select, since they come
    after QUALIFY (#4330)."""
    qualified = [s for s in tree.find_all(sge.Select) if s.args.get("qualify") is not None]
    # Checked before any of them is rewritten: the names are the query's own.
    for sel in qualified:
        if any(i.name.startswith(("_w", _QUALIFY_COLUMN)) for i in sel.find_all(sge.Identifier)):
            raise SqlUnsupported(
                "QUALIFY in a query that names a column `_w…` or `_sverify_qualify…`",
                construct="QUALIFY",
            )
        _check_qualify_names(tree, sel)
        _name_inputs(sel)
    filters = len(list(tree.find_all(sge.Where)))
    for sel in reversed(qualified):  # an inner one before the select around it
        own = len(sel.expressions)
        # A new outer SELECT around a copy: `eliminate_qualify` moves the select
        # it is given, and `replace` then finds it in its new place, so the query
        # kept the inner select without its filter (#5335).
        new = eliminate_qualify(sel.copy())
        inner = new.args["from_"].this.this
        added = [e.alias for e in inner.expressions[own:]]
        # The columns `_name_inputs` carries are of the inner select alone.
        for e in list(new.expressions):
            if e.name.startswith(_QUALIFY_INPUT):
                e.pop()
        added += [e.alias for e in inner.expressions[:own] if e.alias.startswith(_QUALIFY_INPUT)]
        renamed = {a: _QUALIFY_COLUMN + a.removeprefix("_w") for a in added}
        for i in new.find_all(sge.Identifier):
            if i.name in renamed:
                i.set("this", renamed[i.name])
        hidden = _after_qualify(new, inner)
        for star in new.args["expressions"]:
            if isinstance(star, sge.Star):
                star.set("except_", [sge.column(n) for n in [*renamed.values(), *hidden]])
        if sel is tree:
            tree = new
        else:
            sel.replace(new)
    # Each rewrite adds the filter of its outer SELECT.
    filters += len(qualified)
    if tree.find(sge.Qualify) or len(list(tree.find_all(sge.Where))) != filters:
        raise RuntimeError("a QUALIFY was lost in its rewrite")
    return tree


def _is_output(col: sge.Column, out: sge.Expr) -> bool:
    """Whether `out`, the value of an output alias of `col`'s name, is `col` itself."""
    return (
        isinstance(out, sge.Column)
        and out.name.lower() == col.name.lower()
        and (not col.table or not out.table or col.table.lower() == out.table.lower())
    )


def _in_group_aggregate(col: sge.Column) -> bool:
    """Whether `col` is inside an aggregate of its select's groups, such as the `sum` of
    `rank() OVER (ORDER BY sum(x))`: one that isn't a window's own function."""
    wrappers = (sge.Filter, sge.IgnoreNulls, sge.RespectNulls, sge.WithinGroup)
    node: Any = col
    while not isinstance(node, sge.Select | sge.Qualify):
        up = node.parent
        if isinstance(node, (sge.AggFunc, *wrappers)) and not (
            isinstance(up, (sge.Window, *wrappers)) and up.this is node
        ):
            return True
        node = up
    return False


def _own_input(col: sge.Column, sel: sge.Select) -> bool:
    """Whether `col`, in `sel`'s QUALIFY, can only be an input column of `sel`, which
    `_name_inputs` can carry: it has its table and is in no aggregate of `sel`'s groups, and
    `sel` has no `*` and no second output of its name."""
    return (
        bool(col.table)
        and not _in_group_aggregate(col)
        and col.find_ancestor(sge.Select) is sel
        and not any(e.is_star for e in sel.expressions)
        and sum(e.alias_or_name.lower() == col.name.lower() for e in sel.expressions) == 1
    )


def _is_left_outside(col: sge.Column, sel: sge.Select) -> bool:
    """Whether `col`, in `sel`'s QUALIFY, is named with its table outside a window and an
    aggregate: `eliminate_qualify` keeps the table's name in the outer filter, where there is
    no such table (SG-23, #6981)."""
    return (
        bool(col.table)
        and col.find_ancestor(sge.Select, sge.Window) is sel
        and not _in_group_aggregate(col)
    )


def _name_inputs(sel: sge.Select) -> None:
    """Give an input column that QUALIFY names with its table an alias of its own, where an
    output alias of `sel` repeats its name, which `eliminate_qualify` reads as the output's,
    or where it stands outside a window."""
    outputs = {e.alias.lower(): e.this for e in sel.expressions if isinstance(e, sge.Alias)}
    found = [
        col
        for col in sel.args["qualify"].find_all(sge.Column)
        if _is_left_outside(col, sel)
        or (
            (out := outputs.get(col.name.lower())) is not None
            and not _is_output(col, out)
            and _own_input(col, sel)
        )
    ]
    carried: dict[tuple[str, ...], str] = {}
    for col in found:
        key = tuple(i.sql() if i.quoted else i.name.lower() for i in col.parts)
        if key not in carried:
            carried[key] = f"{_QUALIFY_INPUT}{len(carried)}"
            sel.select(sge.alias_(col.copy(), carried[key]), copy=False)
        col.replace(sge.column(carried[key]))


def _check_qualify_names(tree: sge.Expr, sel: sge.Select) -> None:
    """Refuse a name in `sel`'s QUALIFY that is an output alias and may be an
    input column too, unless both are the same column. DuckDB reads such a name
    as the input column, and the output alias only when no input column has the
    name; `eliminate_qualify` reads it as the alias (#4351, L11). A name
    with its table is an input column, which `_name_inputs` carries if it can. One a `* REPLACE` or
    `* RENAME` makes is refused outside a window (#5337)."""
    made = star_names(sel)
    for col in sel.args["qualify"].find_all(sge.Column):
        if col.name.lower() in made and col.find_ancestor(sge.Window, sge.Qualify) is sel.args.get(
            "qualify"
        ):
            raise SqlUnsupported(
                f"QUALIFY reads {_shown(col)}, a column its SELECT's * REPLACE or * RENAME makes",
                hint="write the filter in a SELECT around it",
                construct="QUALIFY",
            )
    outputs = {e.alias.lower(): e.this for e in sel.expressions if isinstance(e, sge.Alias)}
    inputs: set[str] | None = None
    for col in sel.args["qualify"].find_all(sge.Column):
        name = col.name.lower()
        out = outputs.get(name)
        if out is None or _is_output(col, out) or _own_input(col, sel):
            continue
        if not col.table:
            if inputs is None:
                inputs = input_names(tree, sel)
            if inputs is not None and name not in inputs:
                continue  # only the output column has the name
        why = (
            "the name of an input column and of an output column with another value"
            if col.table or inputs is not None
            else "an output column's name, which an input column may have too"
        )
        raise SqlUnsupported(
            f"QUALIFY reads {_shown(col)}, {why}",
            hint="give the output column another alias",
            construct="QUALIFY",
        )


def input_names(tree: sge.Expr, sel: sge.Select) -> set[str] | None:
    """The column names of `sel`'s sources in `tree`, lowercased: those an
    alias lists (`range(3) t(i)`), else those an input table, a CTE or a
    subquery declares (`_declared_names`). None where a source's names can't
    be read, such as a `*` or a set operation."""
    src = sel.args.get("from_")
    sources = [src.this] if isinstance(src, sge.From) else []
    names: set[str] = set()
    for s in [*sources, *(j.this for j in sel.args.get("joins") or ())]:
        listed = s.alias_column_names
        declared = [(n, True) for n in listed] if listed else _declared_names(tree, s)
        if declared is None:
            return None
        names |= {n.lower() for n, _ in declared}
    return names


def _after_qualify(outer: sge.Expr, inner: sge.Select) -> list[str]:
    """Move `inner`'s DISTINCT, ORDER BY, LIMIT and OFFSET to `outer`, the
    select `eliminate_qualify` put around it: QUALIFY filters before them, so
    left inside they would drop rows QUALIFY keeps or keep its window
    columns among DISTINCT's keys. An ORDER BY key that is an ordinal, `ALL`
    or names an output column orders the outer select directly; another column is
    carried out of `inner` as a column of its own, whose names this returns."""
    if inner.args.get("distinct") is not None:
        if inner.args["distinct"].args.get("on") is not None:
            raise SqlUnsupported(
                "DISTINCT ON with QUALIFY is not supported yet", construct="QUALIFY"
            )
        outer.set("distinct", inner.args["distinct"].pop())
    for key in ("limit", "offset"):
        if inner.args.get(key) is not None:
            outer.set(key, inner.args[key].pop())
    order = inner.args.get("order")
    if order is None:
        return []
    names = [e.alias_or_name for e in outer.expressions if not isinstance(e, sge.Star)]
    hidden: list[str] = []
    for ordered in order.expressions:
        key = ordered.this
        if (isinstance(key, sge.Literal) and not key.is_string) or _is_all(key):
            continue  # an ordinal or ALL: the outer select's columns are the query's
        if isinstance(key, sge.Column) and not key.table and names.count(key.name) == 1:
            key.replace(sge.column(key.name, quoted=key.this.args.get("quoted")))
            continue
        if not isinstance(key, sge.Column) or outer.args.get("distinct") is not None:
            raise SqlUnsupported(
                f"ORDER BY {_shown(key)} with QUALIFY: order by an output column",
                construct="QUALIFY",
            )
        name = f"{_QUALIFY_COLUMN}_o{len(hidden)}"
        inner.select(sge.alias_(key.copy(), name), copy=False)
        key.replace(sge.column(name))
        hidden.append(name)
    outer.set("order", order.pop())
    return hidden


PARSE_REWRITES.extend(
    [
        (_series, (sge.GenerateSeries,)),
        (_group_all, (sge.Group,)),
        (_qualify, (sge.Qualify,)),
        (_values_names, (sge.Values,)),
        (_unpivot, (sge.Pivot,)),
        (_unnest_columns, (sge.Explode,)),
    ]
)
