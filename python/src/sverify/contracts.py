"""Pre- and postconditions for transformations, with postconditions proved in Lean.

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release.

    from ibis import _
    import sverify as sv

    @sv.transform(
        requires={"orders": [_.amount >= 0, _.id.notnull()]},
        ensures=[_.doubled >= 0, _.doubled.notnull(), "id IS NOT NULL"],
    )
    def doubled(orders):
        return orders.filter(orders.amount > 10).select(orders.id, doubled=orders.amount * 2)

Calling `doubled(orders)` builds the Ibis expression as usual. Before it is
returned, `substrait-check --contract` tries to *prove* every postcondition
from the preconditions, the column types and the transformation itself
(`contract_sound` in `analysis/Sverify/Analysis/Contracts.lean`). An unproved
postcondition raises `VerificationError` that says what the checker could establish,
unless `on_unproved` asks for a runtime check or a warning instead.

Preconditions are assumptions about data that comes from outside, so when the
inputs are bound to a backend they are checked on the data at call time.

Contracted transformations compose. When the result of one feeds another, the
downstream precondition is *proved* from the upstream contract instead of
checked on the data, and the downstream postconditions are proved assuming
only what the upstream one guarantees (`Triple.compose` in
`analysis/Sverify/Analysis/Compose.lean`; `verified_after_allowed` in
`SubstraitLean/Compose.lean` states it over every result the reference
allows, for a link the checker decides, which this check does not ask for yet,
#4641):

    @sv.transform(
        requires={"orders": [_.amount >= 0, _.amount < 1_000_000_000, sv.unique("id")]},
        ensures=[_.amount >= 0, _.amount < 1_000_000_000, _.amount.notnull(), sv.unique("id")],
    )
    def paid(orders):
        return orders.filter(orders.amount.notnull())

    @sv.transform(
        requires={"t": [_.amount >= 0, _.amount < 1_000_000_000, _.amount.notnull()]},
        ensures=[_.doubled >= 0, _.doubled.notnull()],
    )
    def doubled(t):
        return t.select(t.id, t.customer, doubled=t.amount * 2)

    doubled(paid(orders))     # `doubled` is proved from `paid`'s guarantees

A link that does not hold raises `CompositionError` naming both sides:
"doubled needs (_.amount >= 0) (it may be FALSE on some rows) on 't'; not_null only
guarantees _.amount.notnull()". Plain Ibis steps in between carry no
guarantees of their own. A composed result can be maintained incrementally
(`sverify.incremental`): its preconditions on the base tables are then
checked on each batch of changes, and its guarantees hold in every state.

Conditions are Ibis expressions (`_.amount >= 0`, or a function of the table)
or SQL snippets (`"amount >= 0"`). SQL snippets are DuckDB's SQL, compiled to
Substrait by sverify's lift (`sverify.sql_lift`).

Runtime checks run each condition's plan, as Lean wrote it, on the engine of
the connection the tables are bound to (`sverify.connect()`), or on the
engine named (`check_engine="polars"`, see `sverify.engines.run`), so the
conditions must be inside the Lean model (F219). A table of another Ibis
backend is checked by Ibis there.
"""

from __future__ import annotations

import contextlib
import functools
import inspect
import json
import math
import os
import re
import sys
import warnings
import weakref
from collections.abc import Callable, Collection, Container, Iterable, Iterator, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from functools import cached_property
from typing import TYPE_CHECKING, Any, Literal, cast

import ibis
import ibis.expr.datatypes as dt
import ibis.expr.operations as ops
import ibis.expr.types as ir
from ibis.common.deferred import Deferred

from sverify import _context, _engines, _hooks, _pipe, _proof_env, _reply, _stages
from sverify import observation as _observation
from sverify._checker import (  # noqa: F401
    INF_MAG,
    MAX_MAG,
    NAN_MAG,
    NEG_ZERO,
    decode_double,
    has_profile,
    per_install,
)
from sverify._checker import _no_profile as _no_profile
from sverify._enums import listed
from sverify._hashes import hash_of
from sverify._hooks import COLLECTING, Collected
from sverify._meta import fresh
from sverify._plugins import (
    SQL_DIALECT,
    _column_type,
    _dialect_tables,
    dialect_semantics,
    input_schema,
    lift_sql,
    plain_tables,
    sql_front_end,
)
from sverify._quarantine import Policy, check_policy
from sverify._text_conditions import declared_text
from sverify._unsupported import ConditionError as _ConditionError
from sverify._unsupported import ConditionFailure as _ConditionFailure
from sverify._unsupported import SverifyWarning as _SverifyWarning
from sverify._unsupported import Unsupported as _Unsupported
from sverify._user_text import did_you_mean
from sverify._verdict import apply_open_measures, contract_request, split_assumed, verdict
from sverify.conditions import (
    ON_DATA,
    InCalendar,
    Inferred,
    TableCondition,
    condition_key,
    distinct_labels,
    expand_keys,
    freeze,
    is_identity,
    qualified_names,
    range_conditions,
    resolve,
)
from sverify.conditions import Approx as _Approx
from sverify.conditions import ArrivesWithin as _ArrivesWithin
from sverify.conditions import AuditError as _AuditError
from sverify.conditions import Discharged as _Discharged
from sverify.conditions import Key as _Key
from sverify.conditions import MaxRows as _MaxRows
from sverify.conditions import NonOverlapping as _NonOverlapping
from sverify.conditions import Postcondition as _Postcondition
from sverify.conditions import PreconditionError as _PreconditionError
from sverify.conditions import References as _References
from sverify.conditions import RowsPer as _RowsPer
from sverify.conditions import Threshold as _Threshold
from sverify.conditions import Unique as _Unique
from sverify.conditions import ensures_keys as _ensures_keys
from sverify.conditions import label as _label
from sverify.conditions import unique as _unique
from sverify.engine import (
    Connection,
    Engine,
    check_collations,
    check_values_there,
    checker_failed,
    connection_of,
    ibis_schema,
    is_time,
    keeps_times_as_text,
    names_time,
    plan_and_differences,
    run_checker,
    step_names_time,
    tables_read_of,
)
from sverify.plan_json import NATIVE_VERDICT
from sverify.proposers import (
    _EPOCH,
    INFER,
    SEARCH,
    Obligation,
    _not_null_condition,
)
from sverify.report import (
    CONSTANT_HINT,
    INFINITE,
    INFINITE_HINT,
    OWN_RAISE,
    SOURCE_THRESHOLD,
    SOURCE_THRESHOLD_HINT,
    SUM_OVERFLOW,
    TRUNC_HINT,
    WINDOW_DECIMAL_SUM,
    Condition,
    Confirmation,
    OnInferred,
    Semantics,
    Transform,
    _by_table,
    _needed,
    _profile_requests,
    _read_under,
    _sum,
    _truncates,
    checked_counts,
    column_facts,
    condition_query,
    proved_not_null,
    reads_duckdbs_sql,
    render_fact,
    violating_rows,
    violations,
)
from sverify.report import ConditionMeaning as _ConditionMeaning
from sverify.report import InferredWarning as _InferredWarning
from sverify.report import Issue as _Issue
from sverify.report import PostconditionError as _PostconditionError
from sverify.report import VerificationError as _VerificationError
from sverify.sql_lift.surface import keyed_table

# The public types this module uses, under private names at run time and bare
# in annotations, so that it re-exports none of them (#2622): import them from
# `sverify` and `sverify.types`.
if TYPE_CHECKING:
    from ibis.common.graph import Node

    from sverify._dialect import DialectDifference
    from sverify._plugins import Reading
    from sverify.conditions import Discharged, Postcondition
    from sverify.counterexample import Counterexample
    from sverify.observation import Lenses
    from sverify.openlineage import Query
    from sverify.report import ColumnFacts, Issue, Needed, Report, VerificationError

type Policies = dict[str, dict[str, set[Policy | None]]]
"""By table and condition label, the `on_violation` of each transform that
states the condition (None: unset)."""


#: The behaviours that raise, as `Engine.refRaisesAt` lists them
#: (`engines/Sverify/Engines/Engine.lean`): one definition, pinned by
#: `test_duckdb_own_verdict.py` against it and against every behaviour of
#: `core/Sverify/Core/Options.lean`.
_RAISES = frozenset({"ERROR", "THROW_EXCEPTION"})

#: The options whose raise a plan lifted from DuckDB's SQL carries as a guard
#: already (D54), which a bound or a literal operand discharges: `MIN % -1`
#: (`MIN_MOD_GUARD`, #2058). Every other option keeps its issue there too.
_LIFT_GUARDED = frozenset({"min_mod_neg_one"})


def _literal_divisors(plan: Mapping[str, Any]) -> bool:
    """Whether the plan has a remainder, and every remainder's divisor is an
    integer literal other than -1 (under casts): then no row reaches
    `MIN % -1`, the lift's own rule (D54) for its guard."""
    from sverify import _plan_read

    fns = _plan_read.function_names(plan)
    divisors: list[Any] = []

    def walk(o: Any) -> None:
        if isinstance(o, dict):
            f = o.get("scalarFunction")
            if isinstance(f, dict):
                name = _plan_read.base_name(fns.get(f.get("functionReference", 0), ""))
                args = f.get("arguments") or []
                if name == "modulus":
                    divisors.append(args[1].get("value") if len(args) == 2 else None)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    def value(e: Any) -> int | None:
        while isinstance(e, dict) and "cast" in e:
            e = e["cast"].get("input")
        lit = e.get("literal") if isinstance(e, dict) else None
        ints = [v for k, v in (lit or {}).items() if k in ("i8", "i16", "i32", "i64")]
        return int(ints[0]) if ints else None

    walk(plan.get("relations"))
    return bool(divisors) and all((v := value(d)) is not None and v != -1 for d in divisors)


def _own_value_raises(
    out: Mapping[str, Any], semantics: str, shown: Callable[[str], str | None]
) -> list[Issue]:
    """Under `semantics`'s own verdict, an error per operation that may raise on the engine's own
    values and not on the exact ones, as the checker lists them (`meaning["raises"]`,
    `Epsilon.ownIssues`; ruling 527): `sqrt(0.1 - AVG(x))`, whose mean DuckDB rounds."""
    from sverify.routes import own_raise_text

    engine = _engines.title(semantics)

    def where(row: Mapping[str, Any]) -> str:
        # The lift's own guards make the checker's text long: the call's name then says enough.
        named = shown(row["expr"])
        return f"{named}, in {row['at']}" if named and len(named) <= 80 else f"in {row['at']}"

    return [
        _Issue(OWN_RAISE, row["expr"], True, shown=f"{where(row)}: {own_raise_text(engine, row)}")
        for row in out["meaning"]["raises"]
    ]


def _own_raises(
    out: Mapping[str, Any], semantics: str, lifted: bool, plan: Mapping[str, Any]
) -> list[Issue]:
    """Under `semantics`'s own verdict, an error per option the plan reads
    where that profile allows a raise the portable profile's does not, with no basis
    (ruling 378 R1): the portable profile's errors do not list it. Fails closed:
    no theorem says the plan never reaches it. A `lifted` plan (from the
    engine's SQL) has none at an option of `_LIFT_GUARDED`, and a plan whose
    divisors are literals other than -1 none at `min_mod_neg_one`."""
    seen: dict[tuple[str, str], _Issue] = {}
    for row in (out.get("meaning") or {}).get("options") or []:
        own, ref = set(row.get(semantics) or ()), set(row.get("reference") or ())
        if row.get("basis") or not own & _RAISES or ref & _RAISES:
            continue
        if lifted and row["option"] in _LIFT_GUARDED:
            continue
        if row["option"] == "min_mod_neg_one" and _literal_divisors(plan):
            continue
        g, o = row["group"], row["option"]
        seen.setdefault(
            (g, o),
            _Issue(
                OWN_RAISE,
                f"{o} ({g})",
                True,
                shown=f"{semantics} may raise at {o} ({g}), which the portable semantics does not",
            ),
        )
    return list(seen.values())


def _own_verdict(out: dict, semantics: str) -> dict:
    """The checker's answer `out` with the verdict under `semantics`'s own
    profile in place of the portable profile's (ruling 375 S1, S4): each
    postcondition and key as `meaning` gives it, and `"profile"` its label.
    The portable profile's verdict stays beside it (`meaning`'s `"portable"`), for
    display only. A postcondition proved under the portable semantics and not under
    the profile names the options without a basis that reach it
    (`"profile_open"`), the checker's `"tainted_by"` where it gives one (ruling
    384) and else every such option of the plan, and says why in words
    (`"profile_why"`): an option the profile pins to a value other than the
    portable profile's, or one it leaves open.

    Raises:
        ValueError: The answer has no verdict labelled `semantics`."""
    meaning = out.get("meaning") or {}
    if meaning.get("profile") != semantics or "raises" not in meaning:
        raise ValueError(
            f"the checker in use gives no verdict under {semantics}'s own profile: "
            "set SVERIFY_CHECKER to a checker built with it"
        )
    from sverify import _user_text
    from sverify.routes import BY_RULE

    unbased = [o for o in meaning.get("options") or [] if not o.get("basis")]
    opened = list(dict.fromkeys(o["option"] for o in unbased))
    # An option the profile pins to one value, unlike the reference's, is not
    # open: the proof does not cover that value yet (#3175).
    pinned = {
        o["option"] for o in unbased if len(o.get(semantics) or ()) == 1 and "open_scope" not in o
    }

    def lost(own: _ConditionMeaning) -> dict:
        reached = list(own.tainted_by) or opened
        return {
            "profile_open": reached or ["an option"],
            "profile_why": _user_text.profile_options(
                _engines.title(semantics),
                [o for o in reached if o not in pinned],
                [o for o in reached if o in pinned],
            ),
        }

    ensures = []
    for ref, own in zip(out["ensures"], _ConditionMeaning._rows(meaning, "ensures"), strict=True):
        row = {**ref, "proved": own.proved}
        if ref.get("proved") and not row["proved"]:
            row.update(lost(own))
        ensures.append(row)
    keys = [
        {
            **{k: v for k, v in own.items() if k != "tainted_by"},
            **(lost(row) if ref.get("proved") and not row.proved else {}),
        }
        for ref, own, row in zip(
            out["keys"], meaning["keys"], _ConditionMeaning._rows(meaning, "keys"), strict=True
        )
    ]
    portable = all(e.get("proved") for e in [*out["ensures"], *out["keys"]])
    # Where the plan orders values as the portable profile does and this one doesn't, its
    # own rows are not this semantics': nothing is proved, a condition or none (ruling 575).
    # The checker's mark, `orders`, stays out of the report. It stands for a sort's key and a
    # comparison alike, never for the order among ties.
    orders = [{k: v for k, v in o.items() if k != "orders"} for o in unbased if o.get("orders")]
    # The engine's verdict says why a run rests on tests, the translated route's reason at
    # first: a native run's is the profile's own (ruling 527, R7).
    engines = dict(out.get("engines") or {})
    if (v := engines.get(semantics)) is not None:
        because = [b for b in v.get("tested_because") or () if b != BY_RULE]
        engines[semantics] = {
            **v,
            "tested_because": because + [BY_RULE] * bool(meaning["raises_tested"]),
        }
    return {
        **out,
        "engines": engines,
        "ensures": ensures,
        "keys": keys,
        "profile": semantics,
        "meaning": {**meaning, "portable": portable},
        **({"transfer": {"ok": False, "failures": orders}} if orders else {}),
    }


#: The rewrite rules the checker may apply to the plan an engine runs, by
#: their report names (`Rule.name`), in place of the gate's defaults
#: (`Rule.onByDefault`, `substrait-check --rules`, #1787). For benches and
#: tests; None takes the defaults.
_RULES: list[str] | None = None


def _expr_semantics(transform: Transform) -> Semantics:
    """The semantics an unstated `verify(semantics=...)` or
    `transform(semantics=...)` takes, from the input alone (ruling 405): the
    one every `sv.sql` step of the expression names, a step on the default
    counting as `"portable"` (#575: an expression whose SQL is all lifted with
    DuckDB's semantics has them, so its report assumes no ±∞ precondition and
    `Report.run` writes no check of one); anything else, `"portable"`. Never
    what happens to be installed: `sv.sql` checked each step's semantics."""
    if isinstance(transform, str):
        return "portable"
    from sverify.ibis_substrait.relations import SQLModel

    sems = {op.semantics or "portable" for op in transform.op().find(SQLModel)}
    return sems.pop() if len(sems) == 1 else "portable"


def semantics_names() -> tuple[str, ...]:
    """The semantics `verify` takes: `"portable"` and each installed engine profile. A
    manifest without a table states none (ruling 688 B3). DuckDB's is one of them,
    though the checker knows it without the package, which holds what the profile
    refuses (#6015)."""
    from sverify import _plugins

    return (
        "portable",
        *sorted(e for e, p in _plugins.plugins().items() if has_profile(e, p)),
    )


def _checked_semantics(semantics: str) -> Semantics:
    if semantics not in semantics_names():
        from sverify import _plugins

        _plugins.plugins().get(semantics)  # an engine two records claim raises here
        from sverify.report_json import RENAMED

        named = ", ".join(map(repr, semantics_names()))
        renamed = f" ({RENAMED})" if semantics == "reference" else ""
        raise _engines.not_installed(semantics) or ValueError(
            f"semantics must be one of {named} (each installed engine profile, "
            f"sverify.engines), not {semantics!r}{renamed}"
        )
    return semantics


def _warning_text(error: VerificationError) -> str:
    """An `UnprovedWarning`'s message: the error's, where the warning's
    `.report` has the details."""
    return str(error).replace("(e.report has the details)", "(.report has the details)", 1)


def _code_literal(dtype: Any, code: int) -> str | None:
    """The SQL literal of a value Lean codes as the integer `code`, for the
    types whose order is the order of their codes: integers, dates (days)
    and timestamps without a time zone (microseconds). None for the rest."""
    try:
        if dtype.is_integer():
            return str(code)
        if dtype.is_date():
            return f"DATE '{(_EPOCH + timedelta(days=code)).date().isoformat()}'"
        if dtype.is_timestamp() and dtype.scale in (None, 6):
            ts = _EPOCH + timedelta(microseconds=code)
            text = ts.isoformat(sep=" ", timespec="microseconds")
            # An instant's literal carries its offset, so no session zone is read (D53).
            return (
                f"TIMESTAMPTZ '{text}+00'" if dtype.timezone is not None else f"TIMESTAMP '{text}'"
            )
    except OverflowError:
        return None
    return None


_INT64_ENDS = (-(2**63), 2**63 - 1)


def _implied_sql(raw: Sequence[dict], schemas: Mapping[str, Any]) -> dict[str, str]:
    """The implied predicates of Lean's report as SQL, per table: the
    disjunction of each abstract row's column bounds. A bound on a type
    without an order-preserving literal is left out, which only weakens the
    condition; a table where some abstract row keeps no bound gets none."""
    out: dict[str, str] = {}
    for entry in raw:
        schema = schemas.get(entry["table"])
        if schema is None:
            continue
        names = list(schema.names)
        disjuncts = []
        for bounds in entry["any"]:
            conj = []
            for b in bounds:
                col = names[b["col"]]
                ref = '"' + col.replace('"', '""') + '"'
                for op, v in ((">=", b["lo"]), ("<=", b["hi"])):
                    if v is None or (schema[col].is_integer() and int(v) in _INT64_ENDS):
                        continue  # no bound, or only the type's own range
                    lit = _code_literal(schema[col], int(v))
                    if lit is not None:
                        conj.append(f"{ref} {op} {lit}")
            if not conj:
                break
            disjuncts.append(" AND ".join(conj))
        else:
            if disjuncts:
                out[entry["table"]] = " OR ".join(f"({d})" for d in disjuncts)
    return out


def _moves(cond: Condition, schema: Any) -> bool:
    """Whether `cond` is an `approx` whose tolerance moves a bound: one that
    moves none is an exact comparison for the routes (`Approx.moves`)."""
    return isinstance(cond, _Approx) and cond.moves(schema)


def _result_schema(transform: Transform, schemas: Mapping[str, Any], semantics: Semantics):
    """The schema of the transform's result: SQL's types come from the lift, so a
    timestamp is described as one (#452)."""
    from sverify.ibis_substrait import sql_model_schema

    if isinstance(transform, str):
        return sql_model_schema(transform, schemas, semantics)
    return transform.schema()


def _typed_lists(transform: Transform, schemas: Mapping[str, Any], semantics: Semantics) -> Any:
    """The result's list columns whose type its SQL gives (`Lifted.typed_lists`)."""
    from sverify.ibis_substrait import SQLModel
    from sverify.ibis_substrait.relations import _lift_alone, lifted

    if isinstance(transform, str):
        lift = _lift_alone(transform, schemas, semantics, SQL_DIALECT)
    elif isinstance(op := transform.op(), SQLModel):
        lift = lifted(op)
    else:
        return frozenset()
    return getattr(lift, "typed_lists", frozenset())


def _stated_labels(requires: Mapping[str, Sequence[Condition]]) -> dict[str, list[str]]:
    """The labels of the preconditions the caller stated, by input: on the
    context only those on its parameters, not its key (D80)."""
    out = {
        t: [_label(c) for c in cs if t != _context.CONTEXT or isinstance(c, _context.Stated)]
        for t, cs in requires.items()
    }
    return {t: labs for t, labs in out.items() if labs or t != _context.CONTEXT}


def _request_labels(
    requires: Mapping[str, Sequence[Condition]],
    planned: Sequence[tuple[str, Condition]],
    schemas: Mapping[str, ibis.Schema],
) -> dict[str, Any]:
    """The labels of a contract request's precondition entries, in the request's
    order: `"requires"` beside its plans (`planned`), each table entry's beside its
    list, and each table's `"text"` facts under the conditions that declare them."""
    out: dict[str, Any] = {"requires": [f"{t}: {_label(c)}" for t, c in planned]}
    for kind in ("keys", "references", "max_rows", "rows_per", "ranges"):
        out[kind] = {
            t: [
                f"{t}: {_label(c)}"
                for c in cs
                if isinstance(c, TableCondition) and c._entry == kind
            ]
            for t, cs in requires.items()
        }
    out["text"] = {
        t: [f"{t}: {_label(c)}" for c in cs if t in schemas and _declared_text(schemas[t], [c])]
        for t, cs in requires.items()
    }
    return out


def _declared_text(schema: ibis.Schema, conds: Sequence[Condition]) -> dict[str, list[str]]:
    """The facts `conds` declare about the text columns, by column position, for the
    request (#1506, D51): the inferred conditions', or the user's own (`declared_text`).
    A column keeps its strongest fact: `"plain"` over `"ascii"` over the agreed alphabets
    (ASCII implies both)."""
    found: dict[str, set[str]] = {}
    table = ibis.table(schema, name="t")
    for c in conds:
        if (told := declared_text(c, table)) is not None:
            assert told.column is not None and told.fact is not None
            found.setdefault(str(table.columns.index(told.column)), set()).add(told.fact)
    out: dict[str, list[str]] = {}
    for pos, facts in found.items():
        strongest = next((f for f in ("plain", "ascii") if f in facts), None)
        out[pos] = [strongest] if strongest else sorted(facts)
    return out


def _suggested(
    bound: dict | None, schemas: Mapping[str, ibis.Schema], assumable: Container[str]
) -> dict[str, list[Condition]]:
    """The preconditions Lean suggests for an unproved postcondition, on the
    tables whose `requires` the caller states; none for a why. A split (one
    choice among several, `x * y >= 0` with both factors `>= 0`) is
    suggested too: `_confirm_suggestions` keeps only what a proof confirms."""
    if bound is None or bound["why"] is not None:
        return {}
    proposal = INFER.propose(Obligation("precondition", schemas, {"needs": bound["needs"]}))
    conds = {} if proposal is None else proposal.value
    return {t: list[Condition](cs) for t, cs in conds.items() if t in assumable and cs}


def _raised(found: Sequence[dict], names: Sequence[str]) -> tuple[str, ...]:
    """Each issue a postcondition's own evaluation may raise (the checker's
    `raises`, #4469), as "overflow in `(x + 1)`", with the transformation's
    column names for Lean's `$i`."""

    def name(m: re.Match[str]) -> str:
        i = int(m[1])
        return names[i] if i < len(names) else m[0]

    return tuple(f"{r['kind']} in `{re.sub(r'\$(\d+)', name, r['expr'])}`" for r in found)


NO_BOUND = "sverify found no bound on an input column that rules it out"


def _why_hint(why: str, show: Callable[[str], str]) -> str:
    """Why no bound on an input column rules an issue out, from the
    inference's reason (`analysis/Sverify/Analysis/Infer.lean`), in the user's terms."""
    m = re.fullmatch(r"it divides by (.+), which the inference does not look into", why)
    if m and re.fullmatch(r"-?0(\.0*)?d?", m[1]):
        return "it divides by the constant 0, so every row it reaches raises: change the divisor"
    m = re.fullmatch(r"it reads a row number or rank, .*: a bound of (\d+) rows .*", why)
    if m:
        n = int(m[1])
        cap = f"2**{n.bit_length()} - 1" if n >= 2**16 and (n + 1) & n == 0 else str(n)
        return (
            "it reads a row number or rank, which is at most the number of rows the window"
            f" reads: state `sv.max_rows({cap})` on the table it reads"
            " (over a join, caps whose product is at most that)"
        )
    m = re.fullmatch(r"(it divides by|it reads|its base is) (.+)(, which .*)", why)
    if m:
        why = f"{m[1]} `{show(m[2])}`{m[3]}"
    return f"{NO_BOUND}: {why}"


_NARROW = {8: "TINYINT", 16: "SMALLINT", 32: "INTEGER"}


def _narrow_range(kind: str, expr: str) -> tuple[str, int, int] | None:
    """The integer type narrower than 64 bits that `expr` casts to (Lean's `INT16(…)`)
    and its range, for a value that may leave it; None for any other issue."""
    m = re.match(r"INT(8|16|32)\(", expr) if kind == "cast out of range" else None
    if m is None:
        return None
    end = 2 ** (int(m[1]) - 1)
    return _NARROW[int(m[1])], -end, end - 1


def _decimal_most(expr: str) -> int | None:
    """The largest whole number of the decimal type that `expr` casts a double to (Lean's
    `TO_DECIMAL_p_s(…)`), None for any other expression."""
    m = re.match(r"TO_DECIMAL_(\d+)_(\d+)\(", expr)
    return None if m is None else 10 ** (int(m[1]) - int(m[2])) - 1


def _narrow_hint(narrow: tuple[str, int, int], state: str | None, element: bool = False) -> str:
    """The ways on for a cast to a narrower integer, whatever it casts (ruling 542, R6):
    `state` is the bound to state where the inference or a guess names one. A list's
    `element` has none."""
    name, lo, hi = narrow
    state = state or "state a bound in `requires` that keeps it inside"
    ways = (
        "cast to a wider type (`requires` bounds columns, not the elements of a list)"
        if element
        else f"{state}, or cast to a wider type that the bound fits"
    )
    return (
        f"the value may leave {name} ({lo} to {hi}): {ways}. "
        f"To keep {'elements' if element else 'rows'} outside the range, give them NULL with "
        f"`CASE WHEN x BETWEEN {lo} AND {hi} THEN … END`, or clamp them with "
        f"`least(greatest(x, {lo}), {hi})`, which also turns NULL into {lo}"
    )


def _hint(
    bound: dict | None,
    schemas: Mapping[str, ibis.Schema],
    assumable: Container[str],
    show: Callable[[str], str] = lambda e: e,
) -> str | None:
    """What a report suggests for one overflow, from what the inference
    found (`analysis/Sverify/Analysis/Infer.lean`)."""
    if bound is None:
        return None
    if bound["why"] is not None:
        return _why_hint(bound["why"], show)
    conds = INFER.conditions(bound["needs"], schemas)
    if not conds:
        return None

    def code(cs: Sequence[Inferred]) -> str:
        return ", ".join(f"`{_label(c)}`" for c in cs)

    parts = []
    for t, cs in conds.items():
        if t in assumable:
            parts.append(_context.where(t, code(cs)))
        else:
            parts.append(f"{code(cs)} in the ensures of {t!r}")
    lead = "no single bound rules it out; for example, state " if bound["split"] else "state "
    return lead + " and ".join(parts)


def column_names(schema: ibis.Schema) -> list[str]:
    return [name for name, _ in schema.items()]


def leaf_tables(expr: ir.Table) -> dict[str, ibis.Schema]:
    """The schemas of the tables `expr` reads, by name (`ibis_substrait._base.leaves`)."""
    from sverify.ibis_substrait._base import leaves

    return {name: t.schema for name, t in leaves(expr.op()).items()}


def bind_params(expr: ir.Table, params: Mapping[ir.Scalar, Any]) -> ir.Table:
    """`expr` with each `ibis.param` in `params` replaced by its value, a
    literal of the parameter's type, as Ibis's `execute(params=...)` binds
    them.

    Raises:
        TypeError: A key is not an `ibis.param`, or a value does not fit its
            type.
    """
    return expr.op().replace(_literals(params)).to_expr()


def _literals(params: Mapping[ir.Scalar, Any]) -> dict[Any, Any]:
    """Each `ibis.param` node in `params` with its value's literal node.

    Raises:
        TypeError: A key is not an `ibis.param`, or a value does not fit its
            type.
    """
    mapping: dict[Any, Any] = {}
    for p, value in params.items():
        op = p.op() if isinstance(p, ir.Expr) else None
        if not isinstance(op, ops.ScalarParameter):
            raise TypeError(f"params keys must be ibis.param expressions, not {p!r}")
        try:
            lit = ibis.literal(value, type=op.dtype)
        except Exception as e:  # noqa: BLE001 - Ibis raises several kinds
            raise TypeError(f"{value!r} is not a value of the parameter's type {op.dtype}") from e
        mapping[op] = lit.op()
    return mapping


def _refuse_context_named(inputs: Collection[str], *conditions: Any) -> None:
    """Refuse an input or a condition that names the context: a contract
    cannot state anything about it (ruling 386, K7), and the report would
    leave out what the proof assumes of it (#4352, M1).

    Raises:
        ValueError: an input, given in `tables` or read by the expression, is
            named `sverify_context`, or a `references` condition among
            `conditions` points at it.
    """
    if _context.CONTEXT in inputs:
        raise ValueError(
            f"{_context.CONTEXT} is the name of the context, the input sverify "
            "supplies for CURRENT_TIMESTAMP, CURRENT_DATE and the unbound parameters; give the "
            "input another name"
        )
    for c in _flat_conditions(conditions):
        table = getattr(c, "table", None)  # a `references`' target, else no string
        if isinstance(table, str) and table == _context.CONTEXT:
            raise ValueError(
                f"{_label(c)}: a contract cannot name the context, {_context.CONTEXT}, yet"
            )


def _flat_conditions(items: Sequence[Any]) -> list[Any]:
    out: list[Any] = []
    for x in items:
        if isinstance(x, Mapping):
            if _context.CONTEXT in x:
                raise ValueError(
                    f"requires: a contract cannot name the context, {_context.CONTEXT}, yet"
                )
            out += _flat_conditions(list(x.values()))
        elif isinstance(x, list | tuple):
            out += _flat_conditions(x)
        else:
            out.append(x)
    return out


def _origins(conds: Sequence[Condition]) -> list[int]:
    """For each condition `expand_keys(conds)` gives, the index in `conds`
    it comes from: a key stands for several."""
    return [i for i, c in enumerate(conds) for _ in expand_keys([c])]


def _listed(requires: Any) -> list[Any]:
    """One table's `requires` given as a list, or as one condition."""
    single = isinstance(requires, str | TableCondition | _Key | _Threshold)
    return [requires] if single else list(requires)


def requires_by_input(
    requires: Mapping[str, Sequence[Condition]] | Sequence[Condition] | None,
    inputs: Sequence[str],
    kind: str = "table",
    error: type[Exception] = ValueError,
) -> dict[str, Sequence[Condition]]:
    """`requires` as a mapping from input to its conditions. A plain
    list is the conditions on the only input; a key that names no input
    raises `error`, naming the key, the inputs and a close match."""
    if requires is None:
        return {}

    def preconditions(conds: Sequence[Condition]) -> list[Condition]:
        for c in conds:
            if isinstance(c, _Threshold):
                raise error(
                    "requires: a threshold lets rows break its condition, so it is no "
                    f"precondition; give the strict condition ({_label(c.cond)}) if every row "
                    "meets it"
                )
        return expand_keys(conds)

    if not isinstance(requires, Mapping):
        conds = _listed(requires)
        if len(inputs) != 1:
            raise error(
                f"requires: a list of conditions needs exactly one input {kind}, and there "
                f"are {len(inputs)} ({', '.join(inputs) or 'none'}); key them by {kind}, "
                "as requires={name: [...]}"
            )
        return {inputs[0]: preconditions(conds)}
    for key in requires:
        if key in inputs:
            continue
        raise error(
            f"requires: unknown {kind} {key!r}; the inputs are: {', '.join(inputs) or 'none'}"
            + did_you_mean(key, inputs)
        )
    return {t: preconditions(cs) for t, cs in requires.items()}


def default_counterexamples() -> int:
    """How many inputs `verify`, a transform's call and
    `ContractedTransform.verify` try per unproved postcondition when not told:
    the `SVERIFY_COUNTEREXAMPLES` environment variable, else 200. An editor
    or a CI step that only needs the verdicts sets it to 0."""
    raw = os.environ.get("SVERIFY_COUNTEREXAMPLES", "").strip()
    if not raw:
        return 200
    try:
        n = int(raw)
    except ValueError:
        raise ValueError(f"SVERIFY_COUNTEREXAMPLES must be an integer, not {raw!r}") from None
    if n < 0:
        raise ValueError(f"SVERIFY_COUNTEREXAMPLES must be 0 or more, not {n}")
    return n


def _counterexamples(n: int | None) -> int:
    """The inputs to try per unproved postcondition: `n`, refused below 0
    as the environment's is (#4502 Z79), else the default."""
    if n is None:
        return default_counterexamples()
    if n < 0:
        raise ValueError(f"counterexamples must be 0 or more, not {n}")
    return n


def verify(
    query: Transform | Query,
    /,
    *,
    requires: Mapping[Any, Sequence[Condition]] | Sequence[Condition] | None = None,
    ensures: Sequence[Condition] = (),
    tables: Mapping[str, Any] | None = None,
    dialect: str = SQL_DIALECT,
    counterexamples: int | None = None,
    params: Mapping[ir.Scalar, Any] | None = None,
    semantics: Semantics | None = None,
    on_inferred: OnInferred = "error",
) -> Report:
    """Try to prove `ensures` about `query` (an Ibis table expression or a
    SQL query) from `requires`, a mapping from table name to conditions.

    `tables` gives the input schemas; it is only needed for SQL transforms.
    For each unproved postcondition, up to `counterexamples` small inputs are
    tried for one that breaks it (`sverify.counterexample`); 0 skips that.

    A proof is about the plan `transform` compiles to, under `Rel.eval`. An
    Ibis expression compiles with sverify's own producer, so it means what
    `docs/portable-semantics.md` ("The Ibis frontend") says, whichever Ibis
    backend it came from; where
    Ibis backends disagree (`%` on Polars, `-0.0 == 0.0` on some backends, …),
    no backend's `execute` is guaranteed to match. `sverify.engines.run`
    runs the verified plan with that meaning (or fails) on DuckDB and
    Polars. A SQL string is SQL in `dialect`, DuckDB's by default, and a SQL
    condition is DuckDB's SQL whatever the dialect. Both are lifted by
    `sverify.sql_lift` with `semantics`: the portable semantics by default,
    or what DuckDB computes with `semantics="duckdb"`. The report says
    which (`Report.semantics`).
    Where the portable semantics reads the SQL differently from DuckDB on a value, the
    lift refuses it with a hint (`CAST(x AS BIGINT)` of a double: write
    `CAST(round(x) AS BIGINT)`) or the report lists it
    (`Report.dialect_differences`).

    Unlike `transform`, `verify` checks nothing on data and raises nothing
    when a postcondition is unproved: it returns the report.

    To get the rows that were proved, run the report (`Report.run`), not the
    expression: Ibis on DuckDB rounds a `Decimal` with more than three decimals,
    so its own `execute` can give rows that break a postcondition (#5149).

    Args:
        query: The transformation, as an Ibis table expression, a SQL
            query, or a `sverify.openlineage.Query` read from the events of
            a dbt or Airflow job (its `schema` facets are the tables, and its
            dialect picks the lift).
        requires: Preconditions, as a mapping from input table name to its
            conditions (Ibis expressions, SQL snippets, `unique` or
            `references`), or, for a transformation with one input, a list
            of its conditions. An unbound `ibis.param` is a key too, with
            Ibis conditions over parameters, where `_` is the parameter
            (`{threshold: [_ > 0]}`). They are assumed, not checked.
            Default: none.
        ensures: Postconditions on the output to prove, including `unique`
            keys. Default: none, which still reports the facts and possible
            runtime errors.
        tables: Input schemas by table name, as Ibis schemas, anything
            `ibis.schema` accepts, Ibis tables, or mappings of column names
            to type names (`{"id": "BIGINT", "name": "VARCHAR NOT NULL"}`),
            read as `dialect` names them for a SQL query, so in DuckDB's
            `"INT8"` is BIGINT and `"FLOAT"` is REAL. Needed for SQL
            transforms; an Ibis expression's own tables are found from it.
        dialect: The dialect of a SQL query, and of the type names in its
            `tables`, as `sverify.sql(dialect=)` takes it: `"duckdb"` (the
            default), `"spark"` with sverify-spark, or `"snowflake"` with
            sverify-snowflake. The report is
            the one `sv.sql(query, dialect=..., tables=...)` gives over those
            tables. A SQL condition in `requires` or `ensures` stays
            DuckDB's SQL: it states a fact about data, and means the same
            beside any query.
        counterexamples: How many small inputs to try per unproved
            postcondition when searching for one that breaks it; 0 skips the
            search. Default: the `SVERIFY_COUNTEREXAMPLES` environment
            variable, else 200 (`default_counterexamples`).
        params: Values for the `ibis.param`s of an Ibis transform, as Ibis's
            `execute(params=...)` takes them. The report is about the
            transform with these values (`bind_params`). A parameter left
            out is any value of its type, NULL included unless the type is
            non-null (`ibis.param("!int64")`), and each run binds it
            (`Report.run(params=...)`).
        semantics: What the SQL `verify` lifts means, the transformation
            if it is a SQL string and every SQL condition: `"portable"`
            (the default), sverify's portable semantics (the portable profile), where an
            operation that would create a NaN raises; or `"duckdb"`, what
            DuckDB computes, NaN and ±inf included. An `sv.sql` expression
            inside an Ibis transformation keeps its own `semantics`. Unstated
            (None), it is the one semantics every `sv.sql` step of the
            transformation names (`sv.sql(..., semantics="duckdb")`), else
            `"portable"`.
            `"polars"` and `"spark"` name the engine's own profile: the
            report's `meaning` is the verdict under it, and the rest of the
            report is the portable route's, which runs rest on
            (`Report.semantics` is `"portable"`).
            `"substrait"` checks an Ibis transformation under Substrait's
            own semantics (`Profile.substrait`): the proof under the
            portable semantics holds there where Substrait allows nothing more at
            the options the plan meets, and the report lists the options
            where it allows more.
        on_inferred: What a precondition sverify infers does. sverify
            infers the bounds on input columns that rule out integer
            overflow (`infer_bounds`: `amount * 2` on BIGINT needs
            `_.amount < 2**62`) and the `IS NOT NULL`s a postcondition
            needs (`Report.needs`). `"error"` (the default): the plan is
            not proved without it, and the report says where it came from
            and how to state it (`Report.needs`). `"warn"`: it is assumed,
            checked on the data before each run, and a warning names it
            (`sverify.errors.InferredWarning`). `"ignore"`: it is assumed and
            checked without a warning. `"off"`: nothing is inferred or
            assumed, so an integer `SUM` that may leave 64 bits, or a double
            operation that may overflow to ±inf, is an error too, which the
            other values check on the data while the job runs
            (`Report.assumed`); each `Issue.hint` suggests a bound.

    Returns:
        A `Report` with the status of each postcondition, the possible
        runtime errors, and what is known about each output column.

    Raises:
        TypeError: `dialect` is given with an Ibis expression or a `Query`,
            or `params` with a SQL query.
        ValueError: `dialect` is not one an installed package reads,
            `requires` names an unknown table, `unique` or
            `references` names an unknown column or table, a parameter's
            condition is refused (`_context.stated`), a condition on a table
            or a postcondition reads an unbound parameter, or the checker
            fails on the request (for example on a plan outside the Lean
            model).

    Examples:
        A SQL query (DuckDB's SQL), with its input schema:

        ```python
        import ibis
        import sverify as sv
        from ibis import _

        orders = ibis.table({"id": "int64", "amount": "int64"}, name="orders")

        report = sv.verify(
            "select id, amount from orders where amount > 0",
            tables={"orders": orders},
            ensures=["amount > 0"],
        )
        report.verdict  # Verdict.PROVED
        ```

        An Ibis expression, with preconditions:

        ```python
        report = sv.verify(
            orders.select(orders.id, total=orders.amount + 1),
            requires={"orders": [_.amount >= 0]},
            ensures=[_.total >= 1],
        )
        str(report.facts["total"])  # 'an integer ≥ 1'
        ```
    """
    # A `Query` exists only once `sverify.openlineage` is imported.
    lineage = sys.modules.get("sverify.openlineage")
    if dialect != SQL_DIALECT and not isinstance(query, str):
        raise TypeError("dialect is a SQL string's; an Ibis expression and a Query bring their own")
    if lineage is not None and isinstance(query, lineage.Query):
        # Its inputs' schema facets are the tables.
        if tables is not None:
            raise TypeError("a Query brings its own tables from the events; give no tables=")
        query, dialect, tables = query._for_verify()
    transform = query
    enums: dict[str, list[str]] = {}
    if isinstance(transform, str):
        if params:
            raise TypeError("params bind the ibis.param values of an Ibis expression, not SQL")
        tables = _dialect_tables(
            dialect, tables or {}, lambda column, t: _column_type(column, t, dialect)
        )
        tables, enums = _enums_as_text(transform, tables, dialect, semantics or "portable")
        if dialect != SQL_DIALECT:
            # Only the tables the query reads are its inputs, so a column of
            # another one refuses nothing.
            given = tables_read_of(transform, tables, dialect)
            under = _sql_semantics(dialect, semantics or "portable")
            transform = _sql_over(transform, given, dialect, under)
    on_inferred = _checked_on_inferred(on_inferred)
    # A parameter is an input too: `requires` may key its conditions by
    # it (ruling 434, C1), and they become the context's.
    requires, by_param = _context.keyed(requires)
    bound: list[str] = []
    if params:
        # The report states the values the proof rests on: those the query or
        # a parameter's condition reads (#4502 Z26).
        reads = set(_context._parameters_in([transform, *by_param.values()]))
        transform = bind_params(transform, params)
        used = [(p, v) for p, v in params.items() if p.op() in reads]
        bound = [f"param{k} ({p.type()}) = {v!r}" for k, (p, v) in enumerate(used, start=1)]
    inputs = list(tables or {})
    if not isinstance(transform, str):
        inputs += [t for t in leaf_tables(transform) if t not in inputs]
    if semantics is None:
        semantics = _expr_semantics(transform)
    # Before anything reads what the engine's package says of its profile.
    semantics = _checked_semantics(semantics)
    # The run's environment values, read from the context source (D80).
    # An `ibis.param` left unbound is an unknown of its type, read from the
    # context too: a run binds it (ruling 434).
    unbound: dict[Any, str] = {}
    if isinstance(transform, str):
        context = _context.of_sql(transform, semantics)
    else:
        transform, context, unbound = _context.of_ibis(transform, semantics, len(bound) + 1)
    stated = _context.stated(by_param, unbound, _literals(params or {}))
    _context.refuse_reads(unbound, requires, ensures)
    _refuse_context_named(inputs, requires, ensures)
    by_input = requires_by_input(requires, inputs)
    # Where each condition the proof reads was given, so that a
    # `ConditionError` names the caller's positions (#4935).
    given = requires if isinstance(requires, Mapping) else {inputs[0]: requires} if by_input else {}
    req_origin = {t: _origins(_listed(cs)) for t, cs in given.items()}
    ens_origin = [
        i
        for i, c in enumerate(ensures)
        for d in expand_keys([c])
        if not isinstance(d, _observation.Lenses)
    ]
    # A function is read once, here, over its table's schema: the proof
    # and every later check state that value (#4325).
    declared = (
        {t: input_schema(s) for t, s in (tables or {}).items()}
        if isinstance(transform, str)
        else leaf_tables(transform)
    )
    by_input = {t: [freeze(c, declared.get(t), t) for c in cs] for t, cs in by_input.items()}
    ensures = expand_keys(ensures)
    _distinct(by_input, ensures)
    if context is not None:
        tables = {**(tables or {}), _context.CONTEXT: context}
        by_input = {
            **by_input,
            _context.CONTEXT: [_unique(), *stated, *_context.clock_ranges(context)],
        }
    try:
        report = infer_bounds(
            transform,
            requires=by_input,
            ensures=ensures,
            tables=tables,
            counterexamples=_counterexamples(counterexamples),
            params=bound,
            infer=on_inferred != "off",
            semantics=semantics,
            on_inferred=on_inferred,
        )
    except _ConditionError as e:
        raise e._placed(req_origin, ens_origin) from e.__cause__
    report._enums = enums
    if context is not None:
        report._context = context.to_pyarrow()
        report._unbound = unbound
    return report


def _enums_as_text(
    query: str, tables: Mapping[str, ir.Table], dialect: str, semantics: str
) -> tuple[dict[str, ir.Table], dict[str, list[str]]]:
    """The input tables of `query` with each `ENUM` column as the text a plan holds,
    where the query orders none, and the names of those columns by table. The lift
    reads them marked once, to refuse one that does (#5377); every plan is of the text."""
    from sverify._enums import holds_enum
    from sverify.ibis_substrait.prune import drop_unmentioned, sql_mentions

    enums = {
        n: columns
        for n, table in tables.items()
        if (columns := [c for c, t in table.schema().items() if holds_enum(t)])
    }
    if enums:
        # A semantics that the dialect does not have is refused after this.
        known = semantics in dialect_semantics(sql_front_end(dialect)[0])
        read = tables_read_of(query, {n: t.schema() for n, t in tables.items()}, dialect)
        schemas = drop_unmentioned(read, sql_mentions(query, dialect))
        lift_sql(dialect, query, schemas, semantics if known else "portable")
    return plain_tables(tables), enums


def _sql_over(
    query: str, tables: Mapping[str, ir.Table], dialect: str, semantics: Semantics
) -> ir.Table:
    """`query` in `dialect` over `tables` as an Ibis table: the lift of
    `sverify.sql(tables=)`, once its arguments are checked. The caller has
    the checker read the plan."""
    from sverify.ibis_substrait import SQLModel, sql_model_schema

    schema = sql_model_schema(query, {n: t.schema() for n, t in tables.items()}, semantics, dialect)
    inputs: Any = tuple(t.op() for t in tables.values())
    return SQLModel(query, inputs, tuple(tables), schema, dialect, semantics).to_expr()


def _sql_semantics(dialect: str, semantics: str) -> Semantics:
    """`semantics`, checked, with `dialect`."""
    from sverify import _plugins
    from sverify._unsupported import PluginConflictError

    try:
        plugin, _ = _plugins.sql_front_end(dialect)
    except PluginConflictError:
        raise  # its own type and code, which callers catch (#4271)
    except ValueError as e:
        raise ValueError(f"sverify.sql: {e}") from None
    # The dialect's own engine's semantics, where the checker has its profile
    # (`EnginePlugin.profile`; DuckDB's through its lift), and the portable one.
    known = sorted(s for s in semantics_names() if s in _plugins.dialect_semantics(plugin))
    if semantics not in known:
        # An engine's semantics whose extra is missing names the extra (ruling 405).
        if (missing := _plugins.not_installed(semantics)) is not None:
            raise missing
        extra = ""
        if semantics == "reference":
            from sverify.report_json import RENAMED

            extra = f" ({RENAMED})"
        elif semantics == plugin.engine:
            extra = (
                f"; {plugin.engine}'s package brings no checker profile for it, "
                "so a plan cannot be verified under it"
            )
        raise ValueError(
            f"sverify.sql: semantics must be {' or '.join(map(repr, known))}, "
            f"not {semantics!r}{extra}"
        )
    return cast(Semantics, semantics)


def infer_bounds(
    transform: Transform,
    *,
    requires: Mapping[str, Sequence[Condition]],
    ensures: Sequence[Condition],
    tables: Mapping[str, ibis.Schema | ir.Table] | None,
    counterexamples: int,
    params: list[str],
    infer: bool = True,
    inputs: Collection[str] | None = None,
    semantics: Semantics = "portable",
    on_inferred: OnInferred,
) -> Report:
    """`verify`, with the bounds that rule out overflow inferred.

    Lean's `analysis/Sverify/Analysis/Infer.lean` runs the range analysis backwards: for
    each overflow it may not rule out, the range of each input column that
    does (`amount * 2` on BIGINT fits when `amount < 2**62`). Those bounds
    are candidates only. The ones on the tables in `assume` (all tables if
    None) are added to `requires`, rounded inward to round numbers, and the
    contract is proved again, as if the user had written them: a wrong bound
    makes that proof fail, never pass wrongly. For the rest, and for
    overflows without a unique bound (the product of two columns), the
    report's `Issue.hint` suggests one.

    `inputs` are the tables whose preconditions the caller states (None:
    all): their bounds are assumed with `infer`, and suggested for
    `requires`; bounds on other tables (results of other contracted
    transformations) are suggested for those tables' `ensures`.

    An observation in `ensures` (`sv.equivalent`) is no condition to prove:
    it goes to `Report.lenses`, and each other postcondition that
    depends on what it ignores says so (`Postcondition.ignores`)."""
    observed, ensures = _observation.split(ensures)
    report = _infer_bounds(
        transform,
        requires,
        ensures,
        tables,
        counterexamples,
        params,
        infer,
        inputs,
        semantics,
        observed or _observation.PLAN_BOUND,
    )
    # The context's key holds by construction: a run binds one row (D80).
    # A condition stated on a parameter is checked on the binding (ruling
    # 434, C5).
    conditions = {
        t: [c for c in cs if t != _context.CONTEXT or isinstance(c, _context.Stated)]
        for t, cs in requires.items()
    }
    conditions = {t: cs for t, cs in conditions.items() if cs or t != _context.CONTEXT}
    _merge(conditions, report._inferred)
    # A function a SQL query's conditions hold is read here, over the
    # verified schema (an Ibis query's were read in `verify`), so a later
    # check states what was proved (#4325).
    report._conditions = {
        t: [freeze(c, report.inputs.get(t), t) for c in cs] for t, cs in conditions.items()
    }
    out = _observed(report, observed or _observation.PLAN_BOUND, ensures)
    out._stated = observed is not None
    from sverify import routes as _routes

    if out.lenses.floats == "plan":
        out.lenses = replace(out.lenses, bound=_routes.plan_bound(out._epsilon))
    else:
        out._floats_on = _routes.floats_on(out)
    out._on_inferred = _checked_on_inferred(on_inferred)
    if out._on_inferred == "error" and any(c._inferred_used for c in out.ensures):
        out.ensures = [_needing(c, out.needs) for c in out.ensures]
    if out._on_inferred == "error" and out.needs and out._stated_facts is not None:
        # No fact rests on a bound the caller did not state (ruling 184, F1).
        out.facts = dict(out._stated_facts)
        out.ensures = [replace(c, nullable=_nullable(c.reads, out.facts)) for c in out.ensures]
        out.output = {
            c: t.copy(nullable=True) if c in out.facts and out.facts[c].nullable else t
            for c, t in out.output.items()
        }
    if on_inferred == "off" and out._margin_checks:
        # Nothing is checked on the data: a threshold filter on a double sum
        # may keep other groups than the reference's (#568).
        out._margin_checks = []
        out._rows_exact = dict.fromkeys(out._rows_exact or {}, False)
    if not out.deterministic and not isinstance(transform, str):
        out.ties = _confirmed_ties(transform, requires, out, tables, params, inputs, semantics)
    out._settle_meaning()
    if on_inferred == "warn" and out._inferred:
        warnings.warn(
            _InferredWarning(
                "assumed inferred precondition(s): "
                + "; ".join(
                    n.split(": declare")[0]
                    for n in out._needs_lines(
                        {t: [_label(c) for c in cs] for t, cs in out._inferred.items()}
                    )
                ),
                out,
            ),
            stacklevel=3,
        )
    return out


OnUnproved = Literal["error", "check", "warn"]


class UnprovedWarning(_SverifyWarning):
    """A transform with `on_unproved="warn"` is built although its contract
    is not proved; its refreshes run unverified (`UnverifiedRunWarning`).

    Attributes:
        report: The `Report` that is not proved.
    """

    def __init__(self, message: str, report: Report | None = None):
        super().__init__(message)
        self.report = report


def _typed(dtypes: Mapping[str, Any], facts: Mapping[str, ColumnFacts]) -> dict[str, Any]:
    """The output's types, not nullable exactly where `facts` proves a column
    never NULL: one value for both (ruling 184, F2). The type Ibis or SQL
    infers says nothing either way: Ibis types `lag()` of a non-NULL column
    as non-NULL (#4327)."""
    return {c: t.copy(nullable=c not in facts or facts[c].nullable) for c, t in dtypes.items()}


def _nullable(reads: Sequence[str] | None, facts: Mapping[str, Any]) -> tuple[str, ...] | None:
    """Of the columns `reads`, those `facts` say may be NULL; None where a
    column has no fact (`Postcondition.nullable`)."""
    if reads is None or any(c not in facts for c in reads):
        return None
    return tuple(c for c in reads if facts[c].nullable)


def _needing(c: Postcondition, needs: Sequence[Needed]) -> Postcondition:
    """`c` not proved where its proof used inferred preconditions (#701),
    with those it may have used as its `needs`: the bounds, and the `IS NOT
    NULL`s inferred for this postcondition; every inferred one where those
    are none (its proof used a NOT NULL inferred for another postcondition)."""
    if not c._inferred_used:
        return c
    used = tuple(
        n for n in needs if n.issue is None or n.issue.kind != NULL_KIND or n.issue.expr == c.label
    )
    return replace(c, proved=False, needs=used or tuple(needs))


def _checked_on_inferred(v: str) -> OnInferred:
    if v not in ("error", "warn", "ignore", "off"):
        raise ValueError(f"on_inferred must be 'error', 'warn', 'ignore' or 'off', not {v!r}")
    return v  # type: ignore[return-value]


def _checked_on_unproved(v: str) -> OnUnproved:
    """`on_unproved`, checked."""
    if v not in ("error", "check", "warn"):
        raise ValueError(f"on_unproved must be 'error', 'check' or 'warn', not {v!r}")
    return v  # type: ignore[return-value]


def _observed(report: Report, observed: Lenses, ensures: Sequence[Condition]) -> Report:
    """`report` with the observation, and each postcondition marked with the
    components it depends on that the observation ignores, or that the plan
    leaves open (D1, D12): the checker's (`ContractCheck`'s `Report.ignores`
    and `Report.tableIgnores`, #1071). A proved condition holds for every
    choice the plan leaves open, so a table condition's open columns apply
    where it is unproved."""
    table = iter(report._table_ignores)
    checked = []
    for cond, c in zip(ensures, report.ensures, strict=True):
        r = _reads(cond, report.output)
        known = next(table, None) if isinstance(cond, TableCondition) else None
        if known is not None:
            opened, ignored = known
            ignores = (
                tuple(ignored) if c.proved else (*opened, *(x for x in ignored if x not in opened))
            )
        elif not isinstance(cond, TableCondition) and c._checker_ignores is not None:
            ignores = c._checker_ignores
        else:
            # The checker did not read the condition (a plan that is not a selection of
            # conditions, or no answer): it may depend on everything the observation ignores.
            ignores = tuple(sorted(set(observed.ignored()) - {"rows", "zeros", "errors"}))
        checked.append(
            replace(
                c,
                reads=None if r is None else tuple(r),
                approx=isinstance(cond, _Approx),
                nullable=_nullable(r, report.facts),
                ignores=ignores,
            )
        )
    return replace(report, ensures=checked, lenses=observed)


def _spelled(name: str, cols: Collection[str]) -> str | None:
    """The output column `name` resolves to, as DuckDB resolves a SQL name:
    the column of that spelling, else the one column that differs only in
    case; None where there is none or several (#4473)."""
    if name in cols:
        return name
    folded = [c for c in cols if c.lower() == name.lower()]
    return folded[0] if len(folded) == 1 else None


def _read_positions(names: list[str], cols: list[str]) -> list[int] | None:
    """The positions of the columns `names` reads among `cols`; None where a
    name resolves to none, so the checker takes every column as read: a
    dropped name freed a route from its restrictions on that column (#4473)."""
    spelled = [_spelled(n, cols) for n in names]
    return None if None in spelled else [cols.index(c) for c in spelled if c is not None]


def _reads(cond: Condition, columns: Mapping[str, Any]) -> list[str] | None:
    """The output columns `cond` reads; None where that is not known."""
    if isinstance(cond, _Unique | _RowsPer):
        return list(cond.cols)
    if isinstance(cond, _NonOverlapping):
        return [cond.lo, cond.hi, *cond.by]
    if isinstance(cond, _References):
        return list(cond.cols)
    if isinstance(cond, _ArrivesWithin):
        return [cond.col]
    if isinstance(cond, _MaxRows):
        return []
    if isinstance(cond, _Approx):
        return _reads(cond.cond, columns)
    if isinstance(cond, str):
        import sqlglot
        from sqlglot import exp

        try:
            parsed = sqlglot.parse_one(cond, read=SQL_DIALECT)
        except sqlglot.errors.ParseError:
            return None
        names = [c.name for c in parsed.find_all(exp.Column)]
        if not columns:
            return names
        spelled = [_spelled(n, columns) for n in names]
        return None if None in spelled else [c for c in spelled if c is not None]
    if not columns:
        return None
    try:
        expr = resolve(cond, ibis.table(ibis.schema(dict(columns)), name="t"))
        return [f.name for f in expr.op().find(ops.Field) if isinstance(f, ops.Field)]
    except Exception:  # noqa: BLE001 - an unreadable condition reads every column
        return None


def _makes_text(cond: Condition, columns: Mapping[str, Any]) -> bool:
    """Whether `cond`, on a table with `columns`, may compute a text beside those of the columns,
    such as a constant; True where that is not known."""
    if isinstance(cond, _Approx):
        return _makes_text(cond.cond, columns)
    if isinstance(cond, _Unique | _RowsPer | _NonOverlapping | _References):
        return False
    if isinstance(cond, _ArrivesWithin | _MaxRows):
        return False
    if isinstance(cond, str):
        import sqlglot
        from sqlglot import exp

        # None of these computes a text from numbers, as a cast, a function or `||` may.
        textless = (
            *(exp.Column, exp.Identifier, exp.Null, exp.Boolean, exp.Paren, exp.Not, exp.Neg),
            *(exp.And, exp.Or, exp.Is, exp.Between, exp.Add, exp.Sub, exp.Mul),
            *(exp.EQ, exp.NEQ, exp.LT, exp.LTE, exp.GT, exp.GTE),
        )
        try:
            nodes = sqlglot.parse_one(cond, read=SQL_DIALECT).walk()
        except sqlglot.errors.ParseError:
            return True
        return any(
            n.is_string if isinstance(n, exp.Literal) else not isinstance(n, textless)
            for n in nodes
        )
    try:
        expr = resolve(cond, ibis.table(ibis.schema(dict(columns)), name="t"))
        return _computes_text(expr.op())
    except Exception:  # noqa: BLE001 - an unreadable condition may compute any text
        return True


def _computes_text(op: Node) -> bool:
    """Whether `op` has a text that isn't a column's: one it computes, or a constant."""
    values: Any = op.find(ops.Value)
    return any("string" in str(v.dtype) for v in values if not isinstance(v, ops.Field))


def _infer_bounds(
    transform: Transform,
    requires: Mapping[str, Sequence[Condition]],
    ensures: Sequence[Condition],
    tables: Mapping[str, ibis.Schema | ir.Table] | None,
    counterexamples: int,
    params: list[str],
    infer: bool,
    inputs: Collection[str] | None,
    semantics: Semantics,
    observed: _observation.Lenses | None = None,
) -> Report:
    # The hints' proofs run when a report is first read (`_confirm_hints`), with
    # what held now, not what the caller has changed since.
    tables = dict(tables) if tables is not None else None
    ensures = list(ensures)
    params = list(params)

    def once(reqs: Mapping[str, Sequence[Condition]], n: int, later: list | None = None):
        return _verify_once(
            transform, reqs, ensures, tables, n, params, inputs, semantics, observed, later=later
        )

    def finish(report: Report, schemas: Mapping[str, Any], widened) -> Report:
        """The reasons and hints each confirmed by a proof (#688)."""

        def proves(cond: Condition) -> bool:
            again = _verify_once(transform, widened, [cond], tables, 0, params, inputs, semantics)
            return all(e.proved for e in again[0].ensures)

        def proved(reqs, conds: Sequence[Condition]) -> list[bool]:
            again = _verify_once(
                transform, reqs, conds, tables, 0, params, inputs, semantics, observed
            )
            return [e.proved for e in again[0].ensures]

        report = _confirm_suggestions(report, requires, ensures, proved)
        report = _key_reasons(transform, report, requires, ensures, schemas, inputs, once)
        report = _null_reasons(transform, report, ensures, proves)
        return _confirm_hints(report, requires, once)

    if not infer:
        report, _raw, schemas = once(requires, counterexamples)
        return finish(report, schemas, requires)
    # Counterexamples only for the final proof: searched on this one where
    # nothing is inferred (`later`).
    later: list[Callable[[int], None]] = []
    report, raw, schemas = once(requires, 0, later)
    # What the stated preconditions alone prove (#701): the postconditions
    # and the columns' facts.
    stated = [c.proved for c in report.ensures]
    stated_facts = report.facts
    extra = {
        t: cs for t, cs in INFER.conditions(raw, schemas).items() if inputs is None or t in inputs
    }
    if extra:
        guarded = and_or_hints(report.issues, transform)
        widened = _widen(requires, extra)
        first = report.issues
        report = once(widened, counterexamples)[0]
        report._inferred = {t: list[Condition](cs) for t, cs in extra.items()}
        report._inferred_from = {
            _label(c): i
            for cs in extra.values()
            for c in cs
            for i in reversed(first)
            if _label(c) in i._labels
        }
        # An inferred precondition that a guard under AND/OR would have made
        # unnecessary with a CASE (#604): say so.
        report._hints += [h for h in guarded if h not in report._hints]
    elif counterexamples and later:
        later[0](counterexamples)
    report = _null_preconditions(transform, report, requires, ensures, inputs, once)
    report = finish(report, schemas, _widen(requires, report._inferred))
    report.ensures = [
        replace(c, _inferred_used=True) if c.proved and not alone else c
        for c, alone in zip(report.ensures, stated, strict=True)
    ]
    report._stated_facts = stated_facts
    # A SUM that may overflow is assumed to fit, and an operation on finite
    # doubles to stay finite (#575), both checked on the data while the job
    # runs: the row caps (#219) and the bounds do not rule them out.
    return split_assumed(report)


#: The kind an inferred `IS NOT NULL` names as its source (#655).
NULL_KIND = "a NULL result"


def _null_preconditions(
    transform: Transform,
    report: Report,
    requires: Mapping[str, Sequence[Condition]],
    ensures: Sequence[Condition],
    inputs: Collection[str] | None,
    once: Callable[..., Any],
) -> Report:
    """`report` with the `IS NOT NULL` preconditions that prove a
    postcondition failing only on NULL (`TRUE or NULL`), inferred like the
    bounds (#655): for each column it reads that passes on an input
    column, `_.<column>.notnull()` on that input, kept if the postcondition
    is then proved. A postcondition that may also be FALSE gets none."""
    if isinstance(transform, str):
        return report
    found: dict[str, list[Condition]] = {}
    source: dict[str, Issue] = {}
    # Each postcondition with its condition, by position (#3087).
    rows = [
        (k, c, cond)
        for k, (c, cond) in enumerate(zip(report.ensures, ensures, strict=True))
        if not isinstance(cond, TableCondition)
    ]
    root = transform.op()
    origin: dict[str, int] = {}
    for k, c, cond in rows:
        if c.proved:
            continue
        if set(c.value.replace(" or ", ", ").split(", ")) != {"TRUE", "NULL"}:
            continue
        for t, base in _input_columns(root, _reads(cond, report.output) or []):
            if inputs is not None and t not in inputs:
                continue
            new = _not_null_condition(base)
            new.column = base
            if _label(new) in {_label(x) for x in [*requires.get(t, []), *found.get(t, [])]}:
                continue
            found.setdefault(t, []).append(new)
            source[_label(new)] = _Issue(NULL_KIND, c.label, False, shown=c.label)
            origin[_label(new)] = k
    if not found:
        return report
    again = once(_widen(requires, report._inferred, found), 0)[0]
    if not all(c.proved or again.ensures[k].proved for k, c, _ in rows):
        # Only where it proves every postcondition that failed on NULL alone.
        kept = {
            t: [x for x in cs if again.ensures[origin[_label(x)]].proved] for t, cs in found.items()
        }
        kept = {t: cs for t, cs in kept.items() if cs}
        if not kept:
            return report
        # Proved again only without some: the same preconditions give the same
        # proof (#3587).
        if sum(map(len, kept.values())) < sum(map(len, found.values())):
            found = kept
            again = once(_widen(requires, report._inferred, found), 0)[0]
    inferred = {t: list(cs) for t, cs in report._inferred.items()}
    _merge(inferred, found)
    again._inferred = inferred
    again._inferred_from = {**report._inferred_from, **source}
    again._hints = report._hints
    return again


def _confirm_hints(report: Report, requires, once) -> Report:
    """`report` whose hints are confirmed by a proof (#688): each possible
    runtime error whose hint proposes preconditions is verified again with
    them added to `requires` (and to what was inferred), and its hint is
    dropped if the error remains. The proofs, one for each distinct hint, run
    when a hint is first read (`Confirmation`): a verdict, a digest and
    `contract_json` read none, so a caller that only reads those pays nothing."""
    inferred = {t: list(cs) for t, cs in report._inferred.items()}
    requires = {t: list(cs) for t, cs in requires.items()}

    def refuted(issues: Sequence[Issue]) -> set[int]:
        tried: dict[str, set[tuple[str, str]]] = {}
        out = set()
        for k, i in enumerate(issues):
            key = repr(
                sorted((t, sorted(_label(c) for c in cs)) for t, cs in i.suggested_requires.items())
            )
            if key not in tried:
                widened = _widen(requires, inferred, i.suggested_requires)
                again = once(widened, 0)[0]
                tried[key] = {(j.kind, j.expr) for j in again.issues if j.error}
            if (i.kind, i.expr) in tried[key]:
                out.add(k)
        return out

    pending = Confirmation(refuted, _proof_env.snapshot())
    issues, held = [], []
    for i in report.issues:
        if i.suggested_requires:
            i = replace(i, _pending=pending)  # reading its advice now would run the proofs
            held.append(i)
        issues.append(i)
    pending.issues = held
    return replace(report, issues=issues) if held else report


def _key_sources(
    transform: Transform, cols: Sequence[str], schemas: Mapping[str, Any]
) -> tuple[str, list[str]] | None:
    """The input table and its columns an output key comes from: traced
    through an Ibis expression, or for SQL, the one input with every column
    of the same name."""
    if isinstance(transform, str):
        origins = [_sql_origin(transform, c, schemas) for c in cols]
    else:
        origins = [_origin(transform.op(), c) for c in cols]
    if any(o is None for o in origins) or len({o[0] for o in origins if o}) != 1:
        return None
    return origins[0][0], [o[1] for o in origins if o]  # type: ignore[index]


def carried(query: ir.Table, plan: str, t: str, cols: Sequence[str]) -> list[str] | None:
    """The columns of `query` that pass the columns `cols` of the base table `t` on
    unchanged, if each has one: by `_origin`, or by the lineage of a query in SQL
    over base tables (`_sql_origin`). None too for several columns where its `plan`
    reads `t` more than once: they may come from two rows of it, as in a self-join."""
    from sverify.engine import objects
    from sverify.ibis_substrait.relations import SQLModel

    if len(cols) > 1:
        reads = [o["namedTable"]["names"] for o in objects(json.loads(plan)) if "namedTable" in o]
        if sum(".".join(names) == t for names in reads) != 1:
            return None
    root = query.op()
    found: dict[str, str] = {}
    for name in query.columns:
        if isinstance(root, SQLModel):
            inputs = dict(zip(root.names, root.inputs, strict=True))
            schemas = {n: r.schema for n, r in inputs.items()}
            read = _sql_origin(root.query, name, schemas, root.dialect or SQL_DIALECT)
            base = None if read is None else _origin(inputs[read[0]], read[1])
        else:
            base = _origin(root, name)
        if base is not None and base[0] == t:
            found.setdefault(base[1], name)
    return [found[c] for c in cols] if found.keys() >= set(cols) else None


def _sql_origin(
    sql: str, col: str, schemas: Mapping[str, Any], dialect: str = SQL_DIALECT
) -> tuple[str, str] | None:
    """The input table and column a SQL query's output column passes on
    unchanged (SQLGlot's lineage), if there is one."""
    import sqlglot.expressions as exp

    from sverify.sql_lift.surface import leaf_column, traced

    try:
        types = {t: {c: str(d) for c, d in sch.items()} for t, sch in schemas.items()}
        root = traced(col, sql, types, dialect)
        nodes = list(root.walk())
    except Exception:  # noqa: BLE001 - no lineage, no origin
        return None
    leaves = [n for n in nodes if not n.downstream]
    for n in nodes:
        e = n.expression.this if isinstance(n.expression, exp.Alias) else n.expression
        if not isinstance(e, exp.Column | exp.Table):
            return None
    if len(leaves) != 1 or not isinstance(leaves[0].source, exp.Table):
        return None
    table = leaves[0].source.name
    names = {c.lower(): c for c in schemas.get(table, ())}
    column = names.get(leaf_column(leaves[0]).lower())
    return None if column is None else (table, column)


def _key_reasons(
    transform: Transform,
    report: Report,
    requires: Mapping[str, Sequence[Condition]],
    ensures: Sequence[Condition],
    schemas: Mapping[str, Any],
    inputs: Collection[str] | None,
    once: Callable[..., Any],
) -> Report:
    """`report` with the reason each unproved `unique(...)` is not a key, in
    terms of the input it comes from (#688): declare the input's key where
    that proves it (checked), say the key is lost on the way where it is
    already declared, or that no key on an input reaches the column. A hash is no key
    whatever the keys of the columns it is computed from are, and says so."""
    keys = {_label(c): c for c in ensures if isinstance(c, _Unique)}
    unproved = any(not c.proved and c.label in keys for c in report.ensures)
    plan = json.loads(report.internal_plan) if unproved and report.internal_plan else {}
    ensured = []
    for c in report.ensures:
        key = keys.get(c.label)
        if c.proved or key is None or c._open_measure is not None:
            ensured.append(c)
            continue
        out = ", ".join(f"`{x}`" for x in key.cols)
        made_of = hash_of(plan, key.cols[0]) if len(key.cols) == 1 else None
        if made_of is not None:
            reason = (
                f"{out} is a hash: two values can have the same one, so no key of the columns "
                "it is computed from proves it unique"
            )
            if made_of:
                code = "sv.unique(" + ", ".join(repr(x) for x in made_of) + ")"
                reason += (
                    f". `{code}`, on the columns it is computed from, may be proved, but does "
                    "not say that the hash is unique"
                )
            ensured.append(replace(c, detail=reason, hash_of=made_of))
            continue
        src = _key_sources(transform, key.cols, schemas)
        if src is None:
            reason = (
                f"{out} {'is' if len(key.cols) == 1 else 'are'} computed, or "
                f"{'comes' if len(key.cols) == 1 else 'come'} from several inputs, "
                "and no key on an input makes it a key here"
            )
        else:
            t, base = src
            want = _unique(*base)
            where = ", ".join(f"{t}.{b}" for b in base)
            stated = {_label(x) for x in requires.get(t, [])}
            came = f"{out} {'comes' if len(key.cols) == 1 else 'come'} from {where}"
            if want._label in stated:
                reason = (
                    f"{came}, whose key {want._label} is lost on the way: a join, a union "
                    "or an UNNEST can repeat a value"
                )
            elif inputs is not None and t not in inputs:
                reason = f"{came}, which has no key on it"
            else:
                widened = {k: list(v) for k, v in requires.items()}
                _merge(widened, report._inferred)
                widened.setdefault(t, []).append(want)
                again = once(widened, 0)[0]
                if any(e.label == c.label and e.proved for e in again.ensures):
                    code = "sv.unique(" + ", ".join(repr(b) for b in base) + ")"
                    reason = f"{came}: declare " + _context.where(t, f"`{code}`")
                else:
                    reason = (
                        f"{came}, and a key there does not make it one here: a join or a "
                        "union can repeat a value"
                    )
        ensured.append(replace(c, detail=f"the preconditions do not make it a key: {reason}"))
    return replace(report, ensures=ensured)


def _null_reasons(
    transform: Transform,
    report: Report,
    ensures: Sequence[Condition],
    proves: Callable[[Condition], bool],
) -> Report:
    """`report` with a way out for each postcondition that fails only on
    NULL (#688): allowing NULL in the column that is NULL, as code in the
    transformation's language, where the checker proves the condition so
    relaxed."""
    conds = {_label(c): c for c in ensures if not isinstance(c, TableCondition)}
    ensured = []
    for c in report.ensures:
        cond = conds.get(c.label)
        parts = set(c.value.replace(" or ", ", ").split(", "))
        if c.proved or cond is None or c.detail or "FALSE" in parts or "NULL" not in parts:
            ensured.append(c)
            continue
        cols = c.nullable if c.nullable is not None else _reads(cond, report.output) or ()
        for col in [x for x in cols if x not in report.facts or report.facts[x].nullable]:
            if isinstance(cond, str) and isinstance(transform, str):
                relaxed: Condition = f"({cond}) OR {col} IS NULL"
                code = relaxed
            elif isinstance(cond, Deferred):
                relaxed = cond | getattr(ibis._, col).isnull()
                code = _label(relaxed)
            else:
                continue
            if proves(relaxed):
                c = replace(
                    c,
                    detail=(
                        f"it may be NULL on some rows, where {col} is NULL: to allow that, "
                        f"state `{code}`"
                    ),
                )
                break
        ensured.append(c)
    return replace(report, ensures=ensured)


def _confirm_suggestions(
    report: Report,
    requires,
    ensures: Sequence[Condition],
    proved: Callable[[Mapping[str, list[Condition]], Sequence[Condition]], list[bool]],
) -> Report:
    """`report` with only the suggestions a proof confirms: each unproved
    postcondition's suggested preconditions are added to `requires` (and to
    what was inferred), and kept if the postcondition is then proved.
    `proved(requires, conditions)` proves only the postconditions given, so
    each suggestion's proof is of the postconditions that share it."""
    pairs = _paired(ensures, report)
    # Postconditions that share a suggestion share its proof, which proves
    # only them. Each by position: two postconditions may share a label (#3087).
    sharing: dict[tuple[str, ...], list[int]] = {}
    for k, (_, c) in enumerate(pairs):
        if c.needs:
            sharing.setdefault(tuple(sorted(f"{n.table}.{n.label}" for n in c.needs)), []).append(k)
    confirmed: set[int] = set()
    for ks in sharing.values():
        widened = _widen(requires, report._inferred, _by_table(report.ensures[ks[0]].needs))
        conds = [pairs[k][0] for k in ks]
        confirmed |= {k for k, ok in zip(ks, proved(widened, conds), strict=True) if ok}
    return replace(
        report,
        ensures=[
            c if not c.needs or k in confirmed else replace(c, needs=())
            for k, c in enumerate(report.ensures)
        ],
    )


def _as_arrow_gives(schemas: Mapping[str, ibis.Schema]) -> dict[str, ibis.Schema]:
    """The input schemas as a table made from them reads back: through Arrow
    (a `timestamp` is `timestamp(6)`), as DuckDB gave them before `verify`
    held no connection. A type its front-end doesn't read keeps its name (`listed`)."""

    def back(s: ibis.Schema) -> ibis.Schema:
        read = ibis.Schema.from_pyarrow(s.to_pyarrow())
        return ibis.schema({c: read[c] if listed(t) is None else t for c, t in s.items()})

    return {n: back(s) for n, s in schemas.items()}


def _mentioned_names(
    transform: Transform,
    requires: Mapping[str, Sequence[Condition]],
    ensures: Sequence[Condition],
    tables: Mapping[str, ibis.Schema | ir.Table] | None = None,
) -> set[str]:
    """The column names the transformation and the conditions read (a column
    none reads is not written into any plan, `ibis_substrait.prune`), or
    `EVERYTHING`."""
    from sverify.ibis_substrait.prune import EVERYTHING, mentions, sql_mentions

    own = sql_mentions(transform) if isinstance(transform, str) else mentions(transform)
    read = _condition_names(transform, requires, ensures, tables)
    return {EVERYTHING} if own is None or read is None else {*own, *read}


def _condition_names(
    transform: Transform,
    requires: Mapping[str, Sequence[Condition]],
    ensures: Sequence[Condition],
    tables: Mapping[str, ibis.Schema | ir.Table] | None = None,
) -> set[str] | None:
    """The column names the conditions read, or None for every one. A condition reads the
    columns it reads bound over its table's full declared schema (`_reads`), never the words
    of its label: a column named `my s` is one column, and `_[2]` is the column at position 2
    before any is left out (#4641, F1)."""
    if isinstance(transform, str):
        schemas = {t: input_schema(s) for t, s in (tables or {}).items()}
        output: dict[str, Any] = {}
    else:
        schemas, output = leaf_tables(transform), dict(transform.schema().items())
    read = [_reads(c, dict(schemas.get(t, {}).items())) for t, cs in requires.items() for c in cs]
    read += [_reads(c, output) for c in ensures]
    return None if any(r is None for r in read) else {w for r in read for w in r or ()}


def _verify_once(
    transform: Transform,
    requires: Mapping[str, Sequence[Condition]],
    ensures: Sequence[Condition],
    *args: Any,
    **kwargs: Any,
) -> tuple[Report, list[dict], dict[str, ibis.Schema]]:
    """`_prove_once` with every plan written over the columns some plan mentions."""
    from sverify.ibis_substrait.prune import mentioning

    tables = args[0] if args else kwargs.get("tables")
    with mentioning(_mentioned_names(transform, requires, ensures, tables)):
        return _prove_once(transform, requires, ensures, *args, **kwargs)


def _prove_once(
    transform: Transform,
    requires: Mapping[str, Sequence[Condition]],
    ensures: Sequence[Condition],
    tables: Mapping[str, ibis.Schema | ir.Table] | None,
    counterexamples: int,
    bound: list[str],
    inputs: Collection[str] | None,
    semantics: Semantics = "portable",
    observed: _observation.Lenses | None = None,
    later: list[Callable[[int], None]] | None = None,
) -> tuple[Report, list[dict], dict[str, ibis.Schema]]:
    """One proof (see `verify`), with the bounds Lean inferred and the input
    schemas. Without counterexamples, a list `later` gets a function that
    searches for them, with a budget, and puts them on the report: what a
    proof with that budget gives, without proving again (#3587)."""
    from sverify.ibis_substrait.prune import drop_unmentioned, mentioned, mentioning

    if semantics in _profile_requests() and isinstance(transform, str):
        raise ValueError(
            f"semantics={semantics!r} checks Ibis transformations; "
            "SQL is DuckDB's, so its semantics is 'duckdb' or 'portable'"
        )
    schemas = {name: input_schema(s) for name, s in (tables or {}).items()}
    if not isinstance(transform, str):
        leaves = leaf_tables(transform)
        # The plan reads a leaf with its own schema, and the conditions name
        # columns by `tables`'s: both must be one schema (#4324).
        for name in leaves.keys() & schemas.keys():
            if schemas[name] != leaves[name]:
                given, read = (
                    "(" + ", ".join(f"{c} {t}" for c, t in sch.items()) + ")"
                    for sch in (schemas[name], leaves[name])
                )
                raise ValueError(
                    f"tables[{name!r}] is {given}, but the expression reads {name!r} as "
                    f"{read}: give the table's own schema, or leave {name!r} out of tables"
                )
        schemas = {**leaves, **schemas}
    declared = schemas
    schemas = drop_unmentioned(schemas, mentioned())
    # The verifier holds schemas, not tables: unbound Ibis tables, and for SQL
    # the schemas as Arrow gives them back.
    sql_schemas = _as_arrow_gives(schemas)
    unbound = {name: ibis.table(schema, name=name) for name, schema in sql_schemas.items()}

    def lift(query: Any) -> Semantics:
        return _read_under(query, semantics)

    differences: dict[DialectDifference, None] = {}

    def plan(query: Transform, where: str = "the query", under: Semantics | None = None) -> Any:
        under = under or lift(query)
        text, found = plan_and_differences(sql_schemas, query, under)
        differences.update(dict.fromkeys(replace(d, where=where) for d in found))
        out = json.loads(text)
        # A plan the profile it is verified under refuses (`Profile.refuse_plan`).
        from sverify import _plugins

        if (p := _plugins.need(under)) is not None and p.profile and p.profile.refuse_plan:
            p.profile.refuse_plan(out)
        return out

    def table_ref(name: str, cond: Condition) -> Transform:
        if isinstance(transform, str) and isinstance(cond, str):
            # The key may be a path of names, such as `shop.orders` (#6389).
            return f"SELECT * FROM {keyed_table(name, SQL_DIALECT).sql(SQL_DIALECT)}"
        return unbound[name]

    def output(cond: Condition) -> Transform:
        """The transformation as `cond` reads it: an Ibis condition on a SQL
        transformation reads the lifted query as an Ibis relation over the
        input tables, as in an `sv.sql` body (#438)."""
        if not isinstance(transform, str) or isinstance(cond, str):
            return transform
        from sverify.ibis_substrait import SQLModel, sql_model_schema

        names = tuple(schemas)
        inputs: Any = tuple(unbound[n].op() for n in names)
        return SQLModel(
            transform,
            inputs,
            names,
            sql_model_schema(transform, schemas, semantics),
            SQL_DIALECT,
            semantics,
        ).to_expr()

    def planned(c: Condition) -> bool:
        """A precondition that is a plan. A table condition is its own entry, and an
        text condition is declared to the checker (`"text"` below)."""
        return not isinstance(c, TableCondition) and not (isinstance(c, Inferred) and c.fact)

    req_conds = [(t, c) for t, cs in requires.items() for c in cs if planned(c)]
    for t, cs in requires.items():
        for c in cs:
            if isinstance(c, _NonOverlapping) and t in schemas:
                c.check_types(t, schemas[t])
            elif isinstance(c, _References):
                c.check_types(t, schemas)

    def columns(c: Condition, t: str | None) -> ibis.Schema | None:
        """The declared columns of the table `t`, or the result's where `t` is None, for a
        SQL condition with a qualified name; None where the condition's table has them."""
        if not isinstance(c, str) or not qualified_names(c):
            return None
        if t is not None:
            return declared.get(t)
        if not isinstance(transform, str):
            return None
        from sverify.ibis_substrait import sql_model_schema

        return sql_model_schema(transform, sql_schemas, lift(transform))

    unreadable: list[_ConditionFailure] = []

    from ibis.common.exceptions import IbisError

    def condition_plan(table: Transform, c: Condition, t: str | None, i: int) -> Any:
        """The plan of the `i`-th condition of `requires[t]`, or of `ensures`
        where `t` is None; one sverify cannot read is collected with where it
        is, so that `ConditionError` names every such condition at once (#699,
        #4935)."""
        side: Literal["requires", "ensures"] = "ensures" if t is None else "requires"
        try:
            # An inferred bound is read as its SQL would be.
            under = lift(c) if isinstance(c, Inferred) else None
            query = condition_query(table, c, lift(c), columns(c, t))
            return plan(query, f"the {side} condition {_label(c)}", under)
        except _Unsupported as e:
            err = e
        except IbisError as e:  # the condition does not type-check (#687)
            err = _Unsupported(f"does not type-check: {e}")
        except AttributeError as e:  # a column the table lacks
            err = _Unsupported(str(e))
        unreadable.append(_ConditionFailure(side, t, i, _label(c), err))
        return None

    req_plans = []
    for t, cs in requires.items():
        for i, c in enumerate(cs):
            if planned(c) and (p := condition_plan(table_ref(t, c), c, t, i)):
                req_plans.append(p)
    ens_plans = []
    for i, c in enumerate(ensures):
        if isinstance(c, TableCondition):
            continue
        p = condition_plan(output(c), c, None, i)
        if p is not None:
            p["relations"][0]["root"]["names"] = [_label(c)]
            ens_plans.append(p)
    if unreadable:
        raise _ConditionError(unreadable)
    transform_plan = plan(transform)
    out_cols: list[str] = transform_plan["relations"][0]["root"]["names"]

    def names(t: str) -> Sequence[str]:
        return column_names(schemas[t])

    def entries(kind: str) -> dict[str, list]:
        return {
            t: [
                c._plan_entry(t, names)
                for c in cs
                if isinstance(c, TableCondition) and c._entry == kind
            ]
            for t, cs in requires.items()
        }

    keys = entries("keys")
    ensures_keys = _ensures_keys(ensures, out_cols)
    foreign_keys = entries("references")
    caps = {t: min(ns) for t, ns in entries("max_rows").items() if ns}
    per_key = {t: ps for t, ps in entries("rows_per").items() if ps}
    ranges = {t: rs for t, rs in entries("ranges").items() if rs}
    # What a counterexample's tables must also meet: the row caps, rows per key,
    # ranges and arrivals, checked on rows by the conditions themselves.
    limits = {
        t: [c for c in cs if isinstance(c, _MaxRows | _RowsPer | _NonOverlapping | _ArrivesWithin)]
        for t, cs in requires.items()
    }
    # The context has its one row (D80): verify adds it, and a run binds it
    # (ruling 391, M5). No other input states a lower bound.
    min_rows = {_context.CONTEXT: 1} if _context.CONTEXT in schemas else {}
    contract = contract_request(
        req_plans,
        ens_plans,
        transform_plan,
        {
            "keys": keys,
            "ensures_keys": ensures_keys,
            "references": foreign_keys,
            "max_rows": caps,
            "min_rows": min_rows,
            "rows_per": per_key,
            "ranges": ranges,
            "columns": {t: list(column_names(s)) for t, s in schemas.items()},
            # A table the plan does not read (a stacked transform's input,
            # read through the inner one's result) has no columns to state.
            "text": {
                t: _declared_text(schemas[t], cs) for t, cs in requires.items() if t in schemas
            },
        },
    )

    # What the checker needs to report each postcondition's ignored components
    # itself (#1071, `Report.ignores` and `Report.tableIgnores` in
    # ContractCheck.lean): the observation, the columns each table condition
    # reads, and whether it allows for a tolerance.
    obs = observed or _observation.PLAN_BOUND
    result_schema = _result_schema(transform, schemas, semantics)
    moving = [_moves(c, result_schema) for c in ensures]
    contract["observation"] = {
        "coarsens": [c for c in obs.ignored()],
        # The rows level by name: the plan to run may refine the plan
        # as written up to the order of rows only under `multiset` (#1787).
        "rows": obs.rows,
        "floats_plan": obs.floats == "plan",
        "approx": [
            m for c, m in zip(ensures, moving, strict=True) if not isinstance(c, TableCondition)
        ],
        "sql": isinstance(transform, str),
        # The observation the checker meets each engine's rows against, and what each
        # postcondition reads (`Realize.lean`, #1071). A tolerance goes as the exact
        # decimal of the double the run compares with.
        "lenses": obs._checker_json(),
        "ensures_meta": [
            {
                "kind": "unique"
                if isinstance(c, _Unique)
                else "other"
                if isinstance(c, TableCondition)
                else "expr",
                "approx": m,
                "reads": None
                if (r := _reads(c, dict(result_schema.items()))) is None
                else _read_positions(r, out_cols),
            }
            for c, m in zip(ensures, moving, strict=True)
        ],
        "table_reads": [
            {
                "reads": None if (r := _reads(c, {})) is None else _read_positions(r, out_cols),
                "tolerant": isinstance(c, _observation.Tolerant),
            }
            for c in ensures
            if isinstance(c, TableCondition)
        ],
    }
    if _RULES is not None:
        contract["rules"] = list(_RULES)
    if semantics != "portable":
        # The profile decides which issues are errors (an overflow to ±∞ is
        # the reference's alone, #575) and, for those beyond DuckDB's lift,
        # the report's profile (`underProfile`).
        contract["profile"] = semantics
    # The engines a route may reach: the checker gives each a verdict, those
    # without a profile of their own too (#1166).
    from sverify.routes import translations

    contract["engines"] = sorted(translations())
    code, stdout, stderr = run_checker(("--contract",), json.dumps(contract))
    if code not in (0, 4):
        raise checker_failed("--contract", stderr)
    # Each precondition's entry under the label the user wrote, beside the request
    # (the checker never reads it): what `Report._rewrite_reads` names (ruling 322).
    contract["labels"] = _request_labels(requires, req_conds, schemas)
    # A bound keeps the text it was printed as (`Printed`): its nearest double may
    # lie below it.
    from sverify.routes import Printed

    out = _reply.contract(contract, json.loads(stdout, parse_float=Printed))
    # The checker labels its verdict with the profile it was checked under: the
    # reference's, or Substrait's (`underProfile`); an engine's own verdict
    # comes as `meaning`, under its name. Compared on receipt under every
    # semantics, so a verdict under another profile is never read as this one
    # (#4005).
    under = "substrait" if semantics == "substrait" else "reference"
    if out.get("profile") != under:
        raise ValueError(
            f"the checker answered with a verdict under {out.get('profile')!r}, where "
            f'semantics="{semantics}" needs one under {under!r}: set SVERIFY_CHECKER to a '
            "checker that matches this sverify"
        )
    meaning = out.get("meaning")
    asked = semantics
    if semantics in _profile_requests() and (meaning or {}).get("profile") == semantics:
        # The verdict under the engine's own profile comes as `meaning` (#2545);
        # the rest of the report, and every run, is the portable route's until
        # the engine runs its own semantics natively (ruling 308, V1).
        semantics = "portable"
    elif semantics in _profile_requests() and out.get("profile") != semantics:
        raise _no_profile(semantics)
    elif semantics in NATIVE_VERDICT:
        out = _own_verdict(out, semantics)
    # Whatever the assumed issues do, the engine's own rows meet these (ruling 631): said only
    # under its own profile, the portable one raises there.
    own = meaning if (meaning or {}).get("profile") == asked else None
    own_rows = {k: iter(_ConditionMeaning._rows(own, k)) for k in ("ensures", "keys")}
    result = _result_schema(transform, schemas, semantics)
    typed = _typed_lists(transform, schemas, semantics)
    dtypes = _checker_decimals(dict(result.items()), out.get("outputKinds"), typed)

    def describe(f: dict) -> ColumnFacts:
        dtype = dtypes.get(f["name"])
        text = (render_fact(f["abstract"], dtype) if dtype is not None else None) or f["value"]
        return column_facts(f["abstract"], dtype, text)

    assumable: Container[str] = schemas if inputs is None else inputs
    rows = iter(out["ensures"])
    # Per postcondition, whether it holds on every engine's doubles (#1045).
    robust = iter(out.get("robust") or [])
    key_results = iter(out["keys"])
    req_named = [(t, p) for (t, _), p in zip(req_conds, req_plans, strict=True)]
    ens_iter = iter(ens_plans)
    key_iter = iter(ensures_keys)

    # The postconditions a counterexample is searched for, by position, and
    # what is searched: for `later`, where this proof searches none.
    missed: list[tuple[int, dict | Sequence[int]]] = []

    def find(target: dict | Sequence[int], budget: int = counterexamples) -> Counterexample | None:
        if not budget:
            missed.append((len(checked), target))
            return None
        with _stages.stage("counterexamples"):
            found = SEARCH.propose(
                Obligation(
                    "counterexample",
                    schemas,
                    {
                        "requires": req_named,
                        "keys": keys,
                        "transform": transform_plan,
                        "ensures": target,
                        "budget": budget,
                        "references": foreign_keys,
                        # To print a date as one: `Rel.eval` counts days.
                        "output_types": list(result.values()),
                        "rows": min_rows,
                        "limits": limits,
                        "shown": _context.column_types(schemas),
                    },
                )
            )
            return None if found is None else found.value

    key_open: list[str] = []
    key_allowed = [False]
    key_meaning: list[_ConditionMeaning | None] = [None]
    key_why: list[str] = []

    def next_key() -> tuple[bool, Counterexample | None]:
        row = next(key_results)
        ok = row["proved"]
        key_open[:] = row.get("profile_open") or []
        key_allowed[0] = row.get("allowed") is True
        key_meaning[0] = next(own_rows["keys"], None)
        key_why[:] = [row["profile_why"]] if row.get("profile_why") else []
        cols = next(key_iter)
        return ok, None if ok or key_open else find(cols)

    from sverify import _user_text

    dialect: _user_text.Dialect = "sql" if isinstance(transform, str) else "ibis"
    checked = []
    for c in ensures:
        if isinstance(c, TableCondition):
            key_allowed[0], key_meaning[0] = False, None
            checked.append(c._ensured(out, next_key))
            if (row := key_meaning[0]) is not None:
                checked[-1] = replace(checked[-1], meaning=row)
            if key_allowed[0] and checked[-1].proved:
                checked[-1] = replace(
                    checked[-1],
                    allowed=True,
                    without_assumed=row is not None and row.without_assumed,
                )
            if key_open and not checked[-1].proved:
                checked[-1] = replace(
                    checked[-1],
                    _profile_open=tuple(key_open),
                    _profile_why=key_why[0] if key_why else None,
                )
        else:
            e = next(rows)
            row = next(own_rows["ensures"], None)
            p = next(ens_iter)
            rb = next(robust, None) or {}
            holds_on_engines = _reply.is_yes(rb, "robust") or rb is True
            proved_on = tuple(rb.get("proved_on") or ()) if isinstance(rb, dict) else ()
            ties = bool(e.get("ties"))
            # It depends on how ties are ordered, which the search, on
            # `Rel.eval`'s one order, rarely shows; breaking the ties with
            # a key proves it (#691).
            # The search runs `Rel.eval`, the reference's: it finds nothing
            # where only the engine's own profile leaves the postcondition open.
            opened = e.get("profile_open")
            cex = None if e["proved"] or ties or opened else find(p)
            needs = tuple(
                _needed(t, x, dialect, text=f"{_label(x)} on {t} would prove {e['name']}")
                for t, cs in _suggested(e.get("suggest"), schemas, assumable).items()
                for x in cs
            )
            depends = e.get("depends")
            checked.append(
                _Postcondition(
                    e["name"],
                    e["proved"],
                    e["value"],
                    cex,
                    needs=needs,
                    ties=ties,
                    depends=None if depends is None else tuple(depends),
                    allowed=e.get("allowed") is True,
                    without_assumed=row is not None and row.without_assumed,
                    meaning=row,
                    robust=holds_on_engines,
                    robust_on=proved_on,
                    _checker_ignores=None if (ig := e.get("ignores")) is None else tuple(ig),
                    _profile_open=tuple(opened or ()),
                    _profile_why=e.get("profile_why"),
                    _raises=()
                    if e["proved"]
                    else _raised(e.get("raises") or (), list(result.names)),
                )
            )
        checked[-1] = replace(checked[-1], condition=c)
    # The verdict promises every result the reference allows: an open
    # measure's proof covers one (ruling 377), and so do the column facts
    # unless the checker computes them for it (`facts_allowed`, ruling 383).
    no_facts = apply_open_measures(out, transform_plan, checked)
    seen = _user_text.columns(transform_plan)
    # Every plan a shown expression's literals can come from: a text two
    # literals share (the transform's 3.0000001, a condition's 3.0) is dropped.
    doubles = _user_text.plan_doubles([transform_plan, req_plans, ens_plans])
    temporal = {
        c for sch in [*schemas.values(), result] for c, t in sch.items() if t.is_timestamp()
    }

    def text(n: str) -> str:
        return _user_text.pretty(n, dialect, temporal, doubles)

    def shown(e: str, kind: str | None = None) -> str | None:
        # What may leave its type is an aggregate's result, so it is named by the aggregate.
        nan = kind == "domain error" and re.fullmatch(r"\$\d+", e)
        if nan or kind in (SUM_OVERFLOW, INFINITE):
            found = _user_text.aggregate(e, seen, kind != SUM_OVERFLOW, dialect, text)
            if found is not None:
                return found
        n = _user_text.named(e, transform_plan, seen)
        if n is not None and kind == SUM_OVERFLOW and not re.fullmatch(r"\$\d+", e):
            return f"an aggregate of {text(n)}"
        return None if n is None else text(n)

    def show(e: str) -> str:
        return shown(e) or e

    # The plan as the report keeps it, written once (#1088).
    plan_text = json.dumps(transform_plan)
    raw_facts = [] if no_facts else out["facts"]
    facts = {f["name"]: describe(f) for f in raw_facts}
    report = verdict(
        out,
        request=contract,
        semantics=semantics,
        _dialect=dialect,
        # The context's key is sverify's, not the user's (D80); a condition
        # stated on a parameter is the user's (ruling 434, C5).
        requires=_stated_labels(requires),
        ensures=checked,
        facts=facts,
        issues=_issues(
            out["issues"],
            # Ibis's `//` and `%` floor, and the producer writes them in the
            # reference's form (`floorDivOf`), as does a FLOOR option.
            floor=dialect == "ibis" or '"FLOOR"' in plan_text,
            hint=lambda b: _hint(b, schemas, assumable, show),
            needs=lambda b: INFER.conditions(b["needs"], schemas),
            column=lambda e: _sum_column(transform, e),
            shown=shown,
            guess=lambda e, most: _guess_bounds(e, schemas, assumable, dialect, most),
            dialect=dialect,
            finite=lambda e: _finite_bounds(e, schemas, assumable, dialect),
            partial=_partial_sums_of(transform),
            window_sum=lambda e: _window_decimal_sum(transform, e),
        )
        + (
            _own_raises(out, semantics, dialect == "sql", transform_plan)
            + _own_value_raises(out, semantics, shown)
            if semantics in NATIVE_VERDICT
            else []
        ),
        _params=bound,
        _bounds=_int_bounds(raw_facts, dtypes),
        _implied=_implied_sql(out.get("implied", []), schemas),
        internal_plan=plan_text,
        output=_typed(dtypes, facts),
        _no_facts=no_facts,
        _postconditions=list(ensures),
        inputs=dict(schemas),
    )
    from sverify._vacuity import contradictions

    if not isinstance(transform, str) and report.issues:
        report._hints = overflow_hints(transform, requires, report)
    report._hints += and_or_hints(report.issues, transform)
    if not isinstance(transform, str):
        report._hints += rounding_hints(transform, ensures, checked, raw_facts, dtypes)
        from sverify import _plugins

        plugin = _plugins.need(semantics)
        if plugin is None or plugin.profile is None or not plugin.profile.floor_division:
            # An engine whose `//` and `%` floor computes them as the plan states.
            report._hints += division_hints(transform)
    report._hints += contradictions(requires, schemas)
    report.dialect_differences = tuple(differences)
    report.sql_front_ends = _sql_front_ends(transform)
    if later is not None and missed:
        kept = mentioned()

        def fill(budget: int) -> None:
            with mentioning(kept or ()):
                for k, target in missed:
                    cex = find(target, budget)
                    report.ensures[k] = replace(report.ensures[k], counterexample=cex)

        later.append(fill)
    return report, out["inferred"], schemas


#: The partial sums of a plan's SQL steps, by the width they raise past:
#: (aggregate, engine, fact) for each (`sql_lift.Lifted.partial_sums`).
PartialSums = Mapping[str, tuple[tuple[str, str, str], ...]]


def _partial_sums_of(transform: Any) -> PartialSums:
    """The partial sums the lifts of `transform`'s `sv.sql` steps state, read
    from each step's lift (cached, the plan's own), so that a `sum` the user
    wrote of positive values alone is not named as one (ruling 400)."""
    if isinstance(transform, str):
        return {}
    from sverify.ibis_substrait.relations import SQLModel, lifted

    out: dict[str, dict[tuple[str, str, str], None]] = {}
    for op in transform.op().find(SQLModel):
        for width, found in getattr(lifted(op), "partial_sums", {}).items():
            out.setdefault(width, {}).update(dict.fromkeys(found))
    return {w: tuple(found) for w, found in out.items()}


#: A partial sum the lift adds (`sql_lift._partial_sums`), in Lean's notation:
#: the positive or the negative values of `x`, cast to the accumulator, which
#: a decimal one names (`DECIMAL_p_s`).
_ZERO = r"(?:0|DECIMAL_\d+_\d+\(0\))"
_PARTIAL = re.compile(
    rf"(?:DECIMAL_(?P<p>\d+)_\d+\()?IF \((?:{_ZERO} < (?P<x>.+)|(?P<y>.+) < {_ZERO})\) "
    r"THEN (?:DECIMAL_\d+_\d+\()?(?P<v>.+?)\)? ELSE NULL\)?"
)


def _partial_sum(expr: str, partial: PartialSums, shown: Any) -> str | None:
    """How a report names the issue of a partial sum a lift added
    (`partial`): the positive (or negative) values of `x`, a partial sum of
    `sum(x)` that Spark raises at past 64 bits (or `p` digits) in some order of
    the rows, with its fact. None for any other expression."""
    if not partial or (m := _PARTIAL.fullmatch(expr)) is None:
        return None
    x = m["x"] or m["y"]
    if m["v"] != x:
        return None
    width = "64 bits" if m["p"] is None else f"{m['p']} digits"
    if not (found := partial.get(width)):
        return None
    sign = "positive" if m["x"] else "negative"
    # A bare column the aggregate sums is named by its measure, `sum(x)`.
    name = shown(x) or x
    if inner := re.fullmatch(r"(?:sum|avg|mean)\((.+)\)", name):
        name = inner[1]
    fns = " or ".join(dict.fromkeys(f"{fn}({name})" for fn, _, _ in found))
    engines = " and ".join(dict.fromkeys(engine for _, engine, _ in found))
    facts = ", ".join(dict.fromkeys(fact for _, _, fact in found))
    return (
        f"the {sign} values of {name} (a partial sum of {fns}, which {engines} "
        f"raises at past {width} in some order of the rows, {facts})"
    )


def _sql_front_ends(transform: Any) -> tuple[Reading, ...]:
    """The front-ends that read the SQL of `transform`, one per dialect: its
    `sv.sql` steps', or DuckDB's for a SQL string."""
    from sverify._plugins import read_by
    from sverify.ibis_substrait.relations import SQLModel

    if isinstance(transform, str):
        return (read_by(SQL_DIALECT),)
    found = {op.dialect for op in transform.op().find(SQLModel)}
    return tuple(read_by(d) for d in sorted(found - {None}))


def _finite_bounds(
    shown: str, schemas: Mapping[str, ibis.Schema], assumable: Container[str], dialect: str
) -> dict[str, list[Condition]]:
    """Bounds of ±1e300 on the double column a `sum(x)` or `avg(x)` adds up:
    they keep the sum from being NaN (+inf plus -inf). A hint proposes them
    only where a proof confirms it (`_confirm_hints`)."""
    m = re.fullmatch(r"(?:sum|avg|mean)\((\w+)\)(?: or \w+\(\1\))*", shown)
    out: dict[str, list[Condition]] = {}
    for t, schema in schemas.items():
        if m is None or t not in assumable or m[1] not in schema or not schema[m[1]].is_floating():
            continue
        col = m[1]
        q = f'"{col}"' if not col.isidentifier() else col
        out[t] = (
            [getattr(ibis._, col) >= -1e300, getattr(ibis._, col) <= 1e300]
            if dialect == "ibis"
            else [f"{q} >= -1e300", f"{q} <= 1e300"]
        )
    return out


def _guess_bounds(
    shown: str,
    schemas: Mapping[str, ibis.Schema],
    assumable: Container[str],
    dialect: str,
    most: int | None = None,
) -> dict[str, list[Condition]]:
    """Bounds on the input columns an expression names, wide enough for
    most data: timestamps and dates in [1900, 2200), integers within ±10⁹,
    doubles and decimals within ±10⁶, and numbers within ±`most` where given.
    A hint proposes them only where a proof confirms they rule its issue
    out (`_confirm_hints`, #688)."""
    names = set(re.findall(r"(?<![\w.'\"])([A-Za-z_]\w*)\b(?!\s*\()", shown))
    names |= set(re.findall(r"\w+\(([A-Za-z_]\w*)\)", shown))
    out: dict[str, list[Condition]] = {}
    for t, schema in schemas.items():
        if t not in assumable:
            continue
        for col, dtype in schema.items():
            if col not in names:
                continue
            q = f'"{col}"' if not col.isidentifier() else col
            if dtype.is_timestamp() or dtype.is_date():
                ctor, sql = ("datetime", "TIMESTAMP") if dtype.is_timestamp() else ("date", "DATE")
                instant = dtype.is_timestamp() and bool(getattr(dtype, "timezone", None))
                if instant and dialect != "ibis":
                    continue  # TIMESTAMPTZ '…' follows the session zone in SQL (D53)
                # An instant is bounded by instants (D69, #1725): a naive bound is refused.
                zone = UTC if instant else None
                lo, hi = (
                    (datetime(1900, 1, 1, tzinfo=zone), datetime(2200, 1, 1, tzinfo=zone))
                    if ctor == "datetime"
                    else (date(1900, 1, 1), date(2200, 1, 1))
                )
                conds: list[Condition] = (
                    [getattr(ibis._, col) >= lo, getattr(ibis._, col) < hi]
                    if dialect == "ibis"
                    else [f"{q} >= {sql} '1900-01-01'", f"{q} < {sql} '2200-01-01'"]
                )
            elif dtype.is_numeric():
                end = min(10**9 if dtype.is_integer() else 10**6, most or 10**9)
                conds = (
                    [getattr(ibis._, col) >= -end, getattr(ibis._, col) <= end]
                    if dialect == "ibis"
                    else [f"{q} >= -{end}", f"{q} <= {end}"]
                )
            else:
                continue
            out.setdefault(t, []).extend(conds)
    return out


def _merged_bound(bounds: Sequence[dict | None]) -> dict | None:
    """One inference result for the issues reported as one (`_issues`): the
    bounds each needs, the tightest per column, where every one has bounds;
    else the first reason none does."""
    if len(bounds) == 1:
        return bounds[0]
    found = [b for b in bounds if b is not None]
    if len(found) < len(bounds):
        return next((b for b in found if b["why"] is not None), None)
    if why := next((b for b in found if b["why"] is not None), None):
        return why
    ranges: dict[tuple[str, int], dict] = {}
    other: list[dict] = []
    for b in found:
        for n in b["needs"]:
            if "lo" not in n and "hi" not in n:
                if n not in other:
                    other.append(n)
                continue
            have = ranges.setdefault((n["table"], n["col"]), {**n})
            for k, pick in (("lo", max), ("hi", min)):
                vals = [int(v) for v in (have.get(k), n.get(k)) if v is not None]
                have[k] = str(pick(vals)) if vals else None
    return {
        "why": None,
        "split": any(b["split"] for b in found),
        "needs": [*ranges.values(), *other],
    }


def _issues(
    raw: Sequence[dict],
    floor: bool,
    hint: Callable[[dict | None], str | None],
    needs: Callable[[dict], Mapping[str, Sequence[Inferred]]],
    column: Callable[[str], str | None],
    shown: Callable[..., str | None],
    guess: Callable[[str, int | None], dict[str, list[Condition]]] = lambda e, most: {},
    dialect: str = "ibis",
    finite: Callable[[str], dict[str, list[Condition]]] = lambda e: {},
    partial: PartialSums | None = None,
    window_sum: Callable[[str], str | None] = lambda e: None,
) -> list[Issue]:
    """The checker's issues, one per expression the user wrote and kind
    (#687): the sub-expressions of an expression that may overflow, and the
    branches of the portable profile's form of a floor division (`_user_text.fold`),
    are reported as the expression, with the bounds that rule out all of
    them. A partial sum the lift added for `partial`'s engine is named by
    its cause (`_partial_sum`). `Issue.expr` stays the checker's text, by which
    a refresh finds the issue's check; what is shown names a list's element."""
    from sverify._user_text import fold, past_lambdas

    groups: dict[tuple[str, int, str], list[dict]] = {}
    # `$0` is another value under a lambda than outside it.
    places = [(i["kind"], i["bound"]["lambdas"] if i["bound"] else 0) for i in raw]
    for place in dict.fromkeys(places):
        members = [i for i, p in zip(raw, places, strict=True) if p == place]
        for i, key in zip(members, fold([i["expr"] for i in members], floor), strict=True):
            groups.setdefault((*place, key), []).append(i)
    out = []
    for (kind, lambdas, key), members in groups.items():
        expr = past_lambdas(key, lambdas)
        # An assumed issue is ruled out by a precondition as an error is
        # (`Issue.assumed`): inferred, and checked on the data while the job
        # runs where the bounds do not prove it.
        assumed = any(i.get("assumed", False) for i in members)
        error = any(i["error"] for i in members) or assumed
        constant = any(i.get("constant", False) for i in members)
        bound = _merged_bound([i["bound"] for i in members])
        if constant:
            text = CONSTANT_HINT
        elif kind == SUM_OVERFLOW and (limit := window_sum(expr)):
            text = limit
        elif kind == SOURCE_THRESHOLD:
            text = SOURCE_THRESHOLD_HINT
        elif any(i["error"] for i in members):
            text = hint(bound)
        else:
            text = INFINITE_HINT if kind == INFINITE else None
        code: Mapping[str, Sequence[Condition]] = (
            needs(bound) if bound and bound.get("why") is None else {}
        )
        user = shown(expr, kind)
        if kind == SUM_OVERFLOW and (cause := _partial_sum(expr, partial or {}, shown)):
            user = cause
        fallback = None
        narrow = None if constant or not error else _narrow_range(kind, expr)
        if narrow and text and bound:
            if bound["why"] is None:
                text = _narrow_hint(narrow, text)
            elif text.startswith(NO_BOUND):
                text = _narrow_hint(narrow, None, element=bool(bound.get("lambdas")))
        # The inference does not reach the columns (a window's value, a cast):
        # bounds on the columns the expression names, if a proof confirms
        # them (#688).
        guessed = (
            guess(user, narrow[2] if narrow else _decimal_most(expr))
            if error and not constant and bound and bound.get("why") and user
            else {}
        )
        if not guessed and error and not constant and kind == "domain error" and user:
            # `sum(x)` is NaN where x holds both +inf and -inf: finite bounds
            # rule it out (`_cause`).
            guessed = finite(user)
        if guessed:
            code, fallback = guessed, text
            text = (
                "bound the columns it reads: state "
                + " and ".join(
                    _context.where(t, ", ".join(f"`{_label(c)}`" for c in cs))
                    for t, cs in guessed.items()
                )
                + " (or tighter bounds your data keeps)"
            )
            if narrow:
                text = _narrow_hint(narrow, text.removeprefix("bound the columns it reads: "))
        out.append(
            _Issue(
                kind,
                key,
                error,
                text,
                column(expr) if kind == SUM_OVERFLOW else None,
                constant,
                any(i.get("under_and_or", False) for i in members),
                tuple(_label(c) for cs in code.values() for c in cs) if not fallback else (),
                user or (expr if lambdas else None),
                # The inference's preconditions, as data; a guess is not one.
                [_needed(t, c, dialect) for t, cs in code.items() for c in cs]
                if error and not fallback
                else [],
                suggested_requires={t: list(cs) for t, cs in code.items()} if error else {},
                unconfirmed=fallback,
                assumed=assumed,
                # The expression rests on the assumed issue where each member does.
                _rests_on=members[0]["rests_on"]
                if len({i["rests_on"] for i in members}) == 1
                else None,
            )
        )
    return out


DIVISION_HINT = (
    "Ibis `//` floors and `%` truncates, so `({a} // {b}) * {b} + {a} % {b} == {a}` "
    "fails for negative {a}: bound {a} below by 0 in `requires`, or write the plan in SQL, "
    "where `//` truncates (guide: 'Integer division in Ibis and SQL')"
)


def division_hints(transform: ir.Table) -> list[str]:
    """For each integer `a // b` and `a % b` the Ibis expression applies to the
    same operands: that the pair does not split `a` for negative values."""
    import ibis.expr.operations as ops

    node = transform.op()
    mods = {
        (m.left, m.right)
        for m in node.find(ops.Modulus)
        if isinstance(m, ops.Modulus) and m.dtype.is_integer()  # pyrefly: ignore
    }
    hints: list[str] = []
    for d in node.find(ops.FloorDivide):
        if isinstance(d, ops.FloorDivide) and d.dtype.is_integer() and (d.left, d.right) in mods:
            hint = DIVISION_HINT.format(a=_ibis_text(d.left), b=_ibis_text(d.right))
            if hint not in hints:
                hints.append(hint)
    return hints


def _ibis_text(node: Any) -> str:
    """An operand as the user wrote it, as far as it is a column or literal."""
    import ibis.expr.operations as ops

    if isinstance(node, ops.Field):
        return node.name
    if isinstance(node, ops.Literal):
        return str(node.value)
    return "the operand"


def rounding_hints(
    transform: ir.Table,
    ensures: Sequence[Condition],
    checked: Sequence[Postcondition],
    facts: Sequence[dict],
    dtypes: Mapping[str, Any],
) -> list[str]:
    """For each unproved comparison of a double column with a number that the
    column's proved bounds miss only by rounding (by at most `1e-6` of the
    number): how far the bound passes it, and the `approx` that proves it."""
    import ibis.expr.operations as ops

    from sverify.observation import rounded_up

    bounds = {}
    for f in facts:
        dtype, b = dtypes.get(f["name"]), f["abstract"].get("int")
        if dtype is not None and dtype.is_floating() and b is not None:
            bounds[f["name"]] = tuple(
                None if v is None else decode_double(int(v)) for v in (b["lo"], b["hi"])
            )
    hints = []
    for cond, c in zip(ensures, checked, strict=True):
        if c.proved or not isinstance(cond, Deferred):
            continue
        try:
            node = cond.resolve(transform).op()
        except Exception:  # noqa: BLE001 - only a hint
            continue
        if not isinstance(node, ops.Less | ops.LessEqual | ops.Greater | ops.GreaterEqual):
            continue
        col, lit = node.left, node.right
        if not (isinstance(col, ops.Field) and isinstance(lit, ops.Literal)):
            continue
        if not lit.dtype.is_numeric() or col.name not in bounds:
            continue
        k = float(lit.value)
        lo, hi = bounds[col.name]
        above = isinstance(node, ops.Less | ops.LessEqual)
        edge = hi if above else lo
        if edge is None or not math.isfinite(edge):
            continue
        excess = edge - k if above else k - edge
        if 0 < excess <= 1e-6 * max(1.0, abs(k)):
            hints.append(
                f"{c.label} holds up to rounding: {col.name} is proved to "
                f"{'exceed' if above else 'fall below'} {repr(k).removesuffix('.0')} by at most "
                f"{rounded_up(excess, 3):g} (#85); state it as sv.approx({c.label})"
            )
    return hints


_INT_TYPES = {8: dt.int8, 16: dt.int16, 32: dt.int32, 64: dt.int64}


def _checker_type(ty: Any, k: dict) -> Any:
    """One column's type as the checker types it (`outputKinds`)."""
    match k["kind"]:
        case "dec":
            return dt.Decimal(k["precision"], k["scale"], nullable=ty.nullable)
        case "int" if k["bits"] in _INT_TYPES:
            return _INT_TYPES[k["bits"]](nullable=ty.nullable)
        case "time" if ty.is_timestamp() and ty.timezone is None:
            return dt.Timestamp(scale=6, nullable=ty.nullable)
        case "instant" if ty.is_timestamp():
            return dt.Timestamp(timezone="UTC", scale=6, nullable=ty.nullable)
        case "float" if ty.is_decimal():
            # A decimal with a double is a double, which Ibis declares as the
            # decimal (ruling 467, M34). A float32 column keeps its type.
            return dt.Float64(nullable=ty.nullable)
        case "list" if "bits" in k and ty.is_array():
            inner = {"kind": "list" if ty.value_type.is_array() else "int", "bits": k["bits"]}
            if ty.value_type.is_array() or ty.value_type.is_integer():
                return ty.copy(value_type=_checker_type(ty.value_type, inner))
    return ty


def _checker_decimals(
    dtypes: dict[str, Any], kinds: Sequence[dict] | None, typed: frozenset[str] = frozenset()
) -> dict[str, Any]:
    """`dtypes` as the run returns them (`outputKinds`, from `Write.relKinds`
    and `Rel.outBits`): a decimal `AVG` or `SUM` and an integer's width differ
    from Ibis's (a computed integer is 64 bits, a passed-through column keeps its
    declared width, a cast has the width it names, and the same goes for the
    integers in a list), a timestamp has
    microseconds, and a decimal combined with a double is a double. The lists in
    `typed` keep their type (`_typed_lists`). A checker
    without the field, or with another number of columns, leaves Ibis's types
    as they are."""
    if kinds is None or len(kinds) != len(dtypes):
        return dtypes
    return {
        name: ty if name in typed else _checker_type(ty, k)
        for (name, ty), k in zip(dtypes.items(), kinds, strict=True)
    }


def _int_bounds(facts: Sequence[dict], dtypes: Mapping[str, Any]) -> dict:
    """The integer bounds of the integer output columns in the checker's `facts`."""
    out = {}
    for f in facts:
        dtype, b = dtypes.get(f["name"]), f["abstract"].get("int")
        if dtype is not None and dtype.is_integer() and b is not None:
            out[f["name"]] = tuple(None if v is None else int(v) for v in (b["lo"], b["hi"]))
    return out


#: The steps that pass every column on as it is. `fill_null`, `unnest` and a
#: `.sql(...)` on a table keep a column's name and may change its values.
_PASSES_ON = (
    ops.Filter,
    ops.Sort,
    ops.Limit,
    ops.Distinct,
    ops.DropNull,
    ops.DropColumns,
    ops.Sample,
    ops.Reference,
    ops.AliasedRelation,
)


def _origin(rel: Node, name: str) -> tuple[str, str] | None:
    """The base table and column that column `name` of relation `rel` passes
    on unchanged, if there is one."""
    if isinstance(rel, ops.UnboundTable | ops.DatabaseTable):
        return rel.name, name
    if isinstance(rel, ops.SelfReference):
        return _origin(rel.parent, name) if name in rel.parent.schema else None
    values = getattr(rel, "values", None)
    if isinstance(rel, ops.Aggregate):
        values = {**rel.groups, **rel.metrics}
    if isinstance(rel, ops.TableUnnest) and name in (rel.column_name, rel.offset):
        return None
    if isinstance(rel, ops.FillNull) and not (
        isinstance(rel.replacements, Mapping) and name not in rel.replacements
    ):
        return None
    if isinstance(rel, (ops.FillNull, *_PASSES_ON)):
        return _origin(rel.parent, name)
    if values is not None:
        return _value_origin(values[name]) if name in values else None
    return None


def _confirmed_ties(
    transform: ir.Table,
    requires: Mapping[str, Sequence[Condition]],
    report: Report,
    tables: Mapping[str, ibis.Schema | ir.Table] | None,
    params: list[str],
    inputs: Collection[str] | None,
    semantics: Semantics,
) -> dict[str, list[str]]:
    """`tie_keys`, where declaring them makes the result determined (#688):
    a key the checker cannot follow to the ORDER BY (through a join, say) is
    not suggested. The keys are labels: `report.ties` names them."""
    stated = {t: {condition_key(c) for c in cs} for t, cs in requires.items()}
    keys = {
        t: [k for k in ks if condition_key(k) not in stated.get(t, set())]
        for t, ks in tie_keys(transform).items()
        if inputs is None or t in inputs
    }
    keys = {t: ks for t, ks in keys.items() if ks}
    if not keys:
        return {}
    widened = _widen(requires, report._inferred)
    for t, ks in keys.items():
        widened.setdefault(t, []).extend(ks)
    again = _infer_bounds(transform, widened, [], tables, 0, params, False, inputs, semantics)
    return {t: [_label(k) for k in ks] for t, ks in keys.items()} if again.deterministic else {}


def tie_keys(expr: ir.Table) -> dict[str, list[Condition]]:
    """The `sv.unique(...)` per input table that leaves no ties in the
    ORDER BY of a window or of an ordered aggregate (`first`, `last`, …):
    its partition (or grouping) and order columns."""
    out: dict[str, list[Condition]] = {}

    def add(fields: Sequence[Any]) -> None:
        cols = [o for f in fields if (o := _value_origin(f)) is not None]
        tables = {t for t, _c in cols}
        if len(tables) != 1 or len(cols) != len(fields):
            return
        (t,) = tables
        key = _unique(*dict.fromkeys(c for _t, c in cols))
        if key not in out.setdefault(t, []):
            out[t].append(key)

    def fields_of(values: Sequence[Any]) -> list[Any]:
        found: list[Any] = []
        for v in values:
            v = getattr(v, "expr", v)
            # The fields of this expression, not of the relations it reads
            # (#4352, M50): a projection's other columns are no key.
            found += [
                f
                for f in v.find(ops.Field, filter=ops.Value)
                if isinstance(f, ops.Field) and f not in found
            ]
        return found

    for agg in expr.op().find(ops.Aggregate):
        if not isinstance(agg, ops.Aggregate):
            continue
        for metric in agg.metrics.values():
            order = getattr(metric, "order_by", None)
            if order:
                add(fields_of([*agg.groups.values(), *order]))
    for win in expr.op().find(ops.WindowFunction):
        if isinstance(win, ops.WindowFunction) and win.order_by:
            add(fields_of([*win.group_by, *win.order_by]))
    return out


def _input_columns(rel: Node, names: Sequence[str]) -> list[tuple[str, str]]:
    """The base table columns the output columns `names` of `rel` read:
    the column itself where it is passed on, else the columns its value
    reads that are passed on (`length(s)` reads `s`)."""
    out: list[tuple[str, str]] = []
    values = getattr(rel, "values", None)
    if isinstance(rel, ops.Aggregate):
        values = {**rel.groups, **rel.metrics}
    for name in names:
        if (o := _origin(rel, name)) is not None:
            found = [o]
        elif values is not None and name in values:
            fields = [f for f in values[name].find(ops.Field) if isinstance(f, ops.Field)]
            found = [o for f in fields if (o := _value_origin(f)) is not None]
        else:
            found = []
        out += [o for o in found if o not in out]
    return out


def _value_origin(value: Node) -> tuple[str, str] | None:
    """The base table and column a value is, if it is a column passed on
    unchanged."""
    if isinstance(value, ops.Field):
        return _origin(value.rel, value.name)
    return None


#: The bound a SUM hint proposes for an unbounded side of a column.
SUM_BOUND = 1_000_000_000


#: What a report suggests for an error under `AND`/`OR` (#604, D19).
#: Fired only where the proof evaluates both operands: an Ibis `&` or `|`,
#: and SQL under an engine's semantics. The portable semantics lifts a SQL
#: AND or OR so the guard protects the operation (D50).
AND_OR_HINT = (
    "`{}` is inside an AND or OR you wrote (`{}`), and the proof evaluates both "
    "operands on every row, as DuckDB and Polars do, so a guard in the other operand "
    "does not keep it from raising. Guard the operation itself with {} (a boolean CASE is "
    "evaluated whole, as AND and OR are), or state the guard as a precondition"
)


_IDENT = re.compile(r"(?<![\w.'\"])([A-Za-z_]\w*)\b(?!\s*\()")


def _user_and_or(transform: Transform) -> list[set[str]]:
    """The columns each AND or OR the user wrote reads: Ibis's `&`, `|`
    (not those the producer writes, such as in a floor division), or SQL's
    `AND`, `OR` (every column, as the SQL is not walked)."""
    if isinstance(transform, str):
        return [set[str]()] if re.search(r"\b(AND|OR)\b", transform, re.IGNORECASE) else []
    found: list[set[str]] = []
    for op in transform.op().find((ops.And, ops.Or, ops.Xor)):
        found.append({str(f.name) for f in op.find(ops.Field)})
    # Ibis splits a filter's `&` into its predicates.
    for op in transform.op().find(ops.Filter):
        if len(op.predicates) > 1:
            found.append({str(f.name) for p in op.predicates for f in p.find(ops.Field)})
    return found


def and_or_hints(issues: Sequence[Issue], transform: Transform | None = None) -> list[str]:
    """`AND_OR_HINT` for each error under an `AND`/`OR` the user wrote, once
    per expression: the checker also counts those the producer writes."""
    dialect = "sql" if isinstance(transform, str) else "ibis"
    held = _user_and_or(transform) if transform is not None else [set()]
    seen = []
    for i in issues:
        e = i.shown or i.expr
        if not (i.error and i.under_and_or) or e in seen:
            continue
        cols = set(_IDENT.findall(e))
        if any(not reads or cols <= reads for reads in held):
            seen.append(e)
    return [_and_or_hint(e, dialect) for e in seen]


def _and_or_hint(e: str, dialect: str = "ibis") -> str:
    """`AND_OR_HINT` for one operation, with the guard written out where it
    is a division: `ibis.cases((_.qty != 0, _.total // _.qty))`."""
    m = re.fullmatch(r"(\w+) (//|/|%) (\w+)", e)
    op = "&` or `|" if dialect == "ibis" else "AND` or `OR"
    if m and not m[3].isdigit():
        a, div, b = m.groups()
        guard = (
            f"`ibis.cases((_.{b} != 0, _.{a} {div} _.{b}))`"
            if dialect == "ibis"
            else f"`CASE WHEN {b} <> 0 THEN {a} {div} {b} END`"
        )
    else:
        guard = (
            f"`ibis.cases((<guard>, {e}))`"
            if dialect == "ibis"
            else f"`CASE WHEN <guard> THEN {e} END`"
        )
    return AND_OR_HINT.format(e, op, guard)


def overflow_hints(
    transform: ir.Table, requires: Mapping[str, Sequence[Condition]], report: Report
) -> list[str]:
    """The bounds to add to `requires` for the overflows `report` names:
    lower and upper bounds on each truncated timestamp or date column, and for
    an integer `SUM` that is checked while the job runs, a bound on the
    column it adds up, with the largest group whose sum then fits 64 bits."""
    hints: list[str] = []
    # An overflow with its own hint (`infer_bounds`) has its exact bounds.
    if any(i.kind == "overflow" and _truncates(i.expr) and not i.hint for i in report.errors):
        kinds = (ops.TimestampTruncate, ops.DateTruncate, ops.TimestampBucket)
        for op in transform.op().find(kinds):
            if (origin := _value_origin(op.arg)) is None:  # type: ignore[attr-defined]
                continue
            table, col = origin
            ctor = "date" if op.arg.dtype.is_date() else "datetime"  # type: ignore[attr-defined]
            hints.append(
                f"{TRUNC_HINT} `{col}` in `requires` of {table}: truncating a value near the "
                f"ends of the timestamp range overflows. For example `_.{col} >= {ctor}(2000, "
                f"1, 1)` and `_.{col} < {ctor}(2100, 1, 1)`"
            )
    if any(_sum(i) for i in report.errors):
        for op in transform.op().find(ops.Sum):
            if (hint := _sum_hint(op, requires)) is not None:
                hints.append(hint)
    return list(dict.fromkeys(hints))


def _sum_column(transform: ir.Table | str, expr: str) -> str | None:
    """The column an integer `SUM` that Lean names `expr` (`$i`, its
    input's i-th column) adds up, named as `_sum_hint` names it, if exactly
    one `SUM` of the transformation matches."""
    if isinstance(transform, str) or not re.fullmatch(r"\$\d+", expr):
        return None
    names = set()
    for op in transform.op().find(ops.Sum):
        arg = op.arg  # type: ignore[attr-defined]
        rels = list(arg.relations)
        if not arg.dtype.is_integer() or len(rels) != 1 or not isinstance(arg, ops.Field):
            continue
        cols = rels[0].schema.names
        if arg.name not in cols or f"${cols.index(arg.name)}" != expr:
            continue
        origin = _value_origin(arg)
        names.add(origin[1] if origin else arg.name)
    return names.pop() if len(names) == 1 else None


#: A window's decimal `SUM` is checked at `WINDOW_DECIMAL_SUM`, not at its
#: type's `DECIMAL(min(38, p + 10), s)` as an aggregate's (#4441 W9).
WINDOW_DECIMAL_SUM_HINT = (
    "a window's SUM of `{column}` is checked at "
    + WINDOW_DECIMAL_SUM
    + ": at scale {scale} a running total past about {limit} is refused"
)


def _window_decimal_sum(transform: ir.Table | str, expr: str) -> str | None:
    """`WINDOW_DECIMAL_SUM_HINT` for the window `SUM` of a decimal column that
    Lean names `expr` (`$i`, its input's i-th column), if exactly one matches."""
    if isinstance(transform, str) or not re.fullmatch(r"\$\d+", expr):
        return None
    found = set()
    for w in transform.op().find(ops.WindowFunction):
        f = w.func  # type: ignore[attr-defined]
        if not isinstance(f, ops.Sum):
            continue
        arg = f.arg  # type: ignore[attr-defined]
        rels = list(arg.relations)
        if not arg.dtype.is_decimal() or len(rels) != 1 or not isinstance(arg, ops.Field):
            continue
        cols = rels[0].schema.names
        if arg.name in cols and f"${cols.index(arg.name)}" == expr:
            found.add((arg.name, arg.dtype.scale or 0))
    if len(found) != 1:
        return None
    ((name, scale),) = found
    limit = f"{(2**63 - 1) / 10**scale:.1e}".replace("e+0", "e").replace("e+", "e")
    return WINDOW_DECIMAL_SUM_HINT.format(column=name, scale=scale, limit=limit)


def _sum_hint(op: Node, requires: Mapping[str, Sequence[Condition]]) -> str | None:
    """The hint for an integer `SUM`: what bounds its argument, and the
    largest group whose sum fits 64 bits."""
    arg = op.arg  # type: ignore[attr-defined]
    rels = list(arg.relations)
    if not arg.dtype.is_integer() or len(rels) != 1:
        return None
    origin = _value_origin(arg)
    what = f"`{origin[1]}`" if origin else f"`{arg.name}`"
    rel = rels[0]
    if isinstance(rel, ops.Filter) and any(
        f.rel not in (rel, rel.parent)  # pyrefly: ignore[missing-attribute]
        for p in rel.predicates
        for f in p.find(ops.Field, filter=ops.Value)
    ):
        # A correlated subquery's filter reads the outer query (#813): its
        # input's rows bound the argument, as loosely as its filter's.
        arg, rel = arg.replace({rel: rel.parent}), rel.parent
    sub = rel.to_expr().select(x=arg.to_expr())
    leaves = leaf_tables(sub)
    known = {
        t: [c for c in cs if not isinstance(c, _References)]
        for t, cs in requires.items()
        if t in leaves
    }
    report = verify(sub, requires=known, counterexamples=0, on_inferred="off")
    lo, hi = report._bounds.get("x", (None, None))
    # A BIGINT's own range bounds nothing: any two of its values may overflow.
    lo = None if lo is None or lo <= -(2**63) else lo
    hi = None if hi is None or hi >= 2**63 - 1 else hi
    where = f"`requires` of {origin[0]}" if origin else f"`requires` (on the columns of {what})"

    def capped(n: int) -> str:
        """The row cap that proves the sum fits (#219): a cap near `n` is
        no cap anyone writes, so a round one (at most a billion) is the example."""
        cap = 10 ** min(len(str(n)) - 1, 9)
        return (
            f"a row cap in {where} proves it: `sv.max_rows({cap:_})` or "
            f"`sv.rows_per(<grouping columns>, at_most={cap:_})`"
        )

    if lo is not None and hi is not None:
        largest = max(abs(lo), abs(hi))
        if largest == 0:
            return None
        rows = (2**63 - 1) // largest
        if rows >= 2**63 - 1:
            # A group has fewer than 2^63 rows (`Rel.sumRows`, #437): the
            # sum fits, and Lean proves it.
            return None
        return (
            f"SUM of {what}: it is in [{lo}, {hi}]. A run by sverify checks the sum; "
            f"{capped(rows)}, and any group of up to {rows:,} rows fits 64 bits"
        )
    col = origin[1] if origin else "x"
    proposed = []
    if hi is None:
        proposed.append(f"`_.{col} <= {SUM_BOUND:_}`")
    if lo is None:
        proposed.append(f"`_.{col} >= {-SUM_BOUND:_}`")
    largest = max(SUM_BOUND, abs(lo or 0), abs(hi or 0))
    rows = (2**63 - 1) // largest
    return (
        f"SUM of {what}: a run by sverify checks the sum. To prove it, bound it in {where}, "
        f"for example {' and '.join(proposed)}; then {capped(rows)}, and any group of up to "
        f"{rows:,} rows fits 64 bits"
    )


@dataclass(frozen=True)
class Fact:
    """What table metadata says about every row of a table, as a SQL
    condition, and where it comes from ("Delta constraint", "file stats @v3").
    The metadata is trusted; facts only discharge preconditions through Lean
    (`contract_sound` on the table itself), never by name."""

    condition: str
    """The condition, as SQL."""
    source: str
    """Where it comes from, such as "Delta constraint" or "file stats @v3"."""
    rows: int | None = None
    """For a row-count fact, at most this many rows; its `condition` is then
    `TRUE` (the record counts of a table format's files)."""
    trusted: bool = True
    """Whether the fact rests on the table's writers (its metadata), so a
    report marks what it proves `trusted` and `refresh(audit=True)` checks
    that on the data. False for a fact that holds by construction, such as
    a source's own filter, which its reader applies."""
    contradiction: str | None = None
    """Set where the metadata contradicts itself, such as a NOT NULL column
    whose files count NULLs: the table then has no metadata facts, and every
    precondition is checked on the data (ruling 380). Its `condition` is
    `TRUE`, and the text says why."""


SCHEMA = "schema"


def register_facts(con: Connection, name: str, facts: Sequence[Fact] | None) -> None:
    """Record (or with None, forget) what metadata says about table `name`.
    Tables without facts only have their preconditions checked on the data:
    an in-memory schema is not enforced. Replacing or dropping the table
    forgets them."""
    if facts is None:
        con._facts.pop(name, None)
    else:
        con._facts[name] = list(facts)


def _refuse_replaced(table: ir.Table, param: str) -> None:
    """Raise if the connection replaced `table` with one of another schema
    since the Ibis table was taken: the proof would read the old schema's
    types, a run the new table's rows (#4475)."""
    op = table.op()
    con = getattr(getattr(op, "source", None), "_sverify_connection", None)
    name = getattr(op, "name", None)
    if con is None or name is None or not con.has(name):
        return
    if ibis_schema(con.schema(name)) != op.schema:  # type: ignore[attr-defined]
        raise ValueError(
            f"{param}: table {name!r} was replaced since this Ibis table was taken, with "
            f"another schema; take it again with con.table({name!r})"
        )


#: The range every DATE and TIMESTAMP read has, by one name in every message.
CALENDAR = "the portable profile's calendar, 0001–9999, the range every DATE and TIMESTAMP read has"


def _calendar_typed(t: dt.DataType) -> bool:
    """Whether the checker takes a value of type `t` to lie in the calendar
    (`typeEnv`): a date, or a timestamp without a time zone. A timestamp with
    one gets no range from its type."""
    return t.is_date() or (isinstance(t, dt.Timestamp) and t.timezone is None)


def _nested_calendar(t: dt.DataType) -> bool:
    """Whether a list or struct type holds a date or a timestamp without a
    time zone, at any depth."""
    if isinstance(t, dt.Array):
        kids: Iterable[dt.DataType] = [t.value_type]
    elif isinstance(t, dt.Struct):
        kids = t.fields.values()
    else:
        return False
    return any(_calendar_typed(k) or _nested_calendar(k) for k in kids)


def _read_type(op: Any, col: str) -> dt.DataType | None:
    """The type that holds every value of the column `col` of the relation `op`, where each
    is one of a table's column, as it is there; None for a computed column, or where unsure."""
    from sverify.ibis_substrait._base import AsIbis

    match op:
        case ops.UnboundTable() | ops.DatabaseTable() | ops.InMemoryTable():
            return op.schema[col].copy(nullable=True)
        case (
            ops.Filter()
            | ops.Sort()
            | ops.Limit()
            | ops.Distinct()
            | ops.DropColumns()
            | ops.DropNull()
            | ops.Sample()
            | ops.Reference()
        ):
            return _read_type(op.parent, col)
        case ops.Union():
            left, right = _read_type(op.left, col), _read_type(op.right, col)
            if isinstance(left, dt.Decimal) and isinstance(right, dt.Decimal):
                if left.scale != right.scale or None in (left.precision, right.precision):
                    return None
                return max(left, right, key=lambda t: t.precision or 0)
            return left if left == right else None
        case ops.Intersection() | ops.Difference():
            return _read_type(op.left, col)
        case ops.Project() | ops.JoinChain() | ops.Aggregate():
            value: Any = dict(op.values)[col]  # type: ignore[call-overload]
            if isinstance(value, (ops.First, ops.Last, ops.Arbitrary, ops.Min, ops.Max, AsIbis)):
                value = value.arg
            return _read_type(value.rel, value.name) if isinstance(value, ops.Field) else None
    return None


def _passes_through(table: ir.Table, col: str) -> bool:
    """Whether `col` of `table` is a column read as it is, through projections
    and operations that only keep, drop or order rows; False where unsure."""
    op = table.op()
    while True:
        if isinstance(op, (ops.UnboundTable, ops.DatabaseTable, ops.InMemoryTable)):
            return True
        if isinstance(op, (ops.Filter, ops.Sort, ops.Limit, ops.Distinct)):
            op = op.parent
        elif isinstance(op, ops.Project) and isinstance(v := op.values.get(col), ops.Field):
            col, op = v.name, v.rel
        else:
            return False


def _in_calendar(schema: ibis.Schema) -> dict[str, str]:
    """That each date and timestamp column of `schema` (one without a time
    zone, which the checker gives no range) lies in the portable
    profile's calendar, 0001-01-01 to 9999-12-31 (D32), as SQL conditions by column.
    The checker takes a column read to lie there by its type (`typeEnv`), a
    composed input's placeholder too, while a computed one need not: so a
    link asks its producer to prove it (#4475).

    No condition compares a timestamp in nanoseconds with a constant, and none
    has to: the checker refuses every operation that makes a new one, a cast or
    `+` say, so each is the value of a column that was read. Its condition holds
    of any value, and has the producer's plan read, which is where such an
    operation is refused (#6925). Once one is supported (#2318), it needs the range."""
    out = {}
    for c, t in schema.items():
        if not _calendar_typed(t):
            continue
        if isinstance(t, dt.Timestamp) and (t.scale or 0) > 6:
            q = '"' + c.replace('"', '""') + '"'
            out[c] = f"{q} IS NULL OR {q} IS NOT NULL"
            continue
        if t.is_date():
            lo, hi = "DATE '0001-01-01'", "DATE '9999-12-31'"
        else:
            lo, hi = "TIMESTAMP '0001-01-01 00:00:00'", "TIMESTAMP '9999-12-31 23:59:59.999999'"
        out[c] = InCalendar(c, lo, hi)
    return out


def table_facts(table: ir.Table) -> list[Fact] | None:
    """Metadata facts of a base table, if it was read from a table format."""
    op = table.op()
    if not isinstance(op, ops.DatabaseTable):
        return None
    con = getattr(op.source, "_sverify_connection", None)
    return None if con is None else con._facts.get(op.name)


@per_install(maxsize=1)
def _told() -> tuple[dict[tuple, tuple[bool, ...]], dict[tuple[str, str], str]]:
    """What `_prove_from` was told by the engines installed: what it proved, and the
    facts the checker cannot read, by the table's schema and the fact's SQL, with why.
    Each is read once per snapshot, and drops alone (ruling 380, T5)."""
    return {}, {}


def _prove_from(
    table: ir.Table, facts: Sequence[str], conds: Sequence[Condition]
) -> tuple[bool, ...]:
    """For each of `conds`, in order, whether Lean proves it about every row
    of `table` from its schema and `facts`. A fact the checker cannot read
    proves nothing and drops alone, into `_told`; the others still count.
    Memoized by what the conditions state (`condition_key`), never by their
    labels (#3087)."""
    _proved_from, _unread = _told()
    name = table.op().name  # type: ignore[attr-defined]
    schema = str(table.schema())
    keys = tuple(condition_key(c) for c in conds)
    key = (name, schema, tuple(facts), keys)
    memo = not any(is_identity(k) for k in keys)
    if not memo or key not in _proved_from:
        proved = (False,) * len(conds)
        readable = [f for f in facts if (schema, f) not in _unread]
        # `verify` reads every condition before it proves anything and names
        # each one it cannot read, so one retry without those is enough.
        for _ in range(2):
            try:
                report = verify(
                    table,
                    requires={name: readable},
                    ensures=conds,
                    counterexamples=0,
                    on_inferred="off",
                )
            except _ConditionError as e:
                bad = [f for f in readable if f in e.errors]
                if not bad:
                    break
                _unread.update({(schema, f): str(e.errors[f]) for f in bad})
                readable = [f for f in readable if f not in bad]
                continue
            except Exception:
                break
            # `report.ensures` is in the order of `conds`, one each.
            if len(report.ensures) == len(conds):
                proved = tuple(report._holds(c) for c in report.ensures)
            break
        if not memo:
            return proved
        _proved_from[key] = proved
    return _proved_from[key]


auditing: ContextVar[bool] = ContextVar("sverify_auditing", default=False)
"""Whether `discharge` runs under `refresh(audit=True)`: then every
precondition metadata discharged is also checked on the data."""


@contextlib.contextmanager
def audited(on: bool) -> Iterator[None]:
    """Run `discharge` under `refresh(audit=on)`."""
    token = auditing.set(on)
    try:
        yield
    finally:
        auditing.reset(token)


def discharge(
    table: ir.Table,
    name: str,
    conds: Sequence[Condition],
    engine: Engine | None,
    facts: Sequence[Fact] | None,
    what: str,
    semantics: str = "portable",
    contract: Mapping[str, Any] | None = None,
) -> list[Discharged]:
    """Establish row conditions on a bound table, reported under `name`, each
    meaning what it meant under `semantics`, the one it was proved under.
    A condition the checked request `contract` holds a plan of is checked on
    the data by that plan (`checked_counts`, #4641).

    With metadata `facts`, each condition is proved from the schema alone if
    possible, else from the schema and the facts of the first sources (in
    order) that suffice. The rest are checked on the data, raising
    `PreconditionError` with "<n> <what> violate <condition>"."""
    out: list[Discharged] = []
    todo = list(conds)
    # Metadata that contradicts itself discharges nothing (ruling 380).
    void = next((f.contradiction for f in facts or [] if f.contradiction), None)
    if void is not None:
        facts = None
    on_data = ON_DATA if void is None else f"{ON_DATA}; {void}"
    # Under audit, what metadata discharged is checked on the data too, in
    # the same plan as the rest (ruling 380, T3).
    audited: dict[int, str] = {}
    # A row cap from a row-count fact of metadata.
    counts = [(f.rows, f.source) for f in facts or [] if f.rows is not None]
    counted = {
        id(c): source
        for c in todo
        if isinstance(c, TableCondition)
        for source in [next((s for n, s in counts if c._capped_by(n)), None)]
        if source is not None
    }
    out += [
        _Discharged(name, _label(c), counted[id(c)], trusted=True) for c in todo if id(c) in counted
    ]
    if auditing.get():
        audited.update(counted)
    todo = [c for c in todo if id(c) not in counted]
    if facts is not None:
        # The schema first, then the facts that hold by construction, so a
        # condition they prove is not marked trusted, then the metadata.
        rowwise_facts = [f for f in facts if f.rows is None]
        ordered = [f for f in rowwise_facts if not f.trusted] + [
            f for f in rowwise_facts if f.trusted
        ]
        stages: dict[str, list[str]] = {SCHEMA: []}
        untrusted = {f.source for f in rowwise_facts if not f.trusted}
        for f in ordered:
            stages.setdefault(f.source, []).append(f.condition)
        assumed: list[str] = []
        for source, extra in stages.items():
            trusted = source not in untrusted
            rowwise = [c for c in todo if not isinstance(c, TableCondition)]
            if not rowwise:
                break
            assumed += extra
            done = {
                id(c)
                for c, ok in zip(rowwise, _prove_from(table, assumed, rowwise), strict=True)
                if ok
            }
            out += [
                _Discharged(name, _label(c), source, isinstance(c, Inferred), trusted=trusted)
                for c in rowwise
                if id(c) in done
            ]
            if trusted and auditing.get():
                audited.update({id(c): source for c in rowwise if id(c) in done})
            todo = [c for c in todo if id(c) not in done]
        schema = str(table.schema())
        unread = [
            f"{f.condition} ({f.source})"
            for f in facts
            if f.rows is None and (schema, f.condition) in _told()[1]
        ]
        if unread:
            on_data = f"{on_data}; unread: {', '.join(unread)}"
    again = [c for c in conds if id(c) in audited]
    # One plan counts them all (`violation_counts`); a condition whose check
    # raised runs alone, so the engine's own error is the one raised.
    checks = todo + again
    read_as = op.name if isinstance(op := table.op(), ops.DatabaseTable) else name
    counts = checked_counts(table, read_as, checks, contract, engine, semantics) if checks else []
    for c, n, error, planned in counts:
        if error is not None and planned:
            # The checked plan raised: no other plan answers for it (ruling 482, G3).
            # No answer breaks no condition, so no condition's policy applies:
            # the store never holds or sets aside on it (amendment P, X1).
            raise _PreconditionError(f"{_label(c)} raised on {name}: {error}", source=name)
        if error is not None:
            n = violations(table, c, engine, semantics)
        if n and id(c) in audited:
            raise _AuditError(
                f"{n} {what} violate {_label(c)}, which {audited[id(c)]} discharged: the "
                "table's metadata is wrong; nothing was applied. Check the writers of "
                f"{name}, or drop the metadata they wrote"
            )
        if id(c) in audited:
            continue
        if n:
            raise _PreconditionError(
                f"{n} {what} violate {_label(c)}" + ("" if void is None else f" ({void})"),
                source=name,
                condition=c,
                rows=violating_rows(table, c),
            )
        out.append(_Discharged(name, _label(c), on_data, isinstance(c, Inferred)))
    return out


def is_bound(table: ir.Table) -> bool:
    try:
        ibis.get_backend(table)
    except Exception:
        return False
    return True


def _computed_elsewhere(table: ir.Table) -> bool:
    """Whether `table` is a query, or another transform's result, that a backend of the caller's
    other than DuckDB computes. Its operations needn't be the proof's: SQLite goes on with NULL
    where `4 / n` or a date overflows (#6991)."""
    op = table.op()
    return (
        not (_is_base(op) and _lookup(op) is None)
        and is_bound(table)
        and connection_of(table) is None
        and not reads_duckdbs_sql(ibis.get_backend(table))
    )


class CompositionError(_VerificationError):
    """A contracted transformation's precondition on an input is not implied
    by what the contracted transformation producing that input guarantees.

    Import it from `sverify.errors`. It is raised when the link is built:
    when a transform is called on another contracted transformation's result,
    or on a node (`sverify.Node`) built from one, stored or not. The message
    names both sides, for example "doubled needs (_.amount >= 0) (it may be
    FALSE on some rows) on 't'; not_null only guarantees _.amount.notnull()". With
    `on_unproved="check"` and a bound input, the precondition is checked on
    the data instead; with `on_unproved="warn"` it is a warning.

    Attributes:
        report: The `Report` of the failed proof of the link.
        consumer: The name of the transformation whose precondition failed.
        param: The parameter of `consumer` that received the input.
        producer: The name of the contracted transformation that produced it.
    """

    code = "composition_not_proved"

    def __init__(self, report: Report, consumer: str, param: str, producer: str, guarantees):
        self.report = report
        self.consumer, self.param, self.producer = consumer, param, producer
        needs = ", ".join(f"{c.label} ({c.why})" for c in report.unproved)
        given = ", ".join(guarantees) or "nothing"
        Exception.__init__(
            self,
            f"{consumer} needs {needs} on {param!r}; {producer} only guarantees {given}; "
            f"state it in {producer}'s `ensures`, "
            'or set `on_unproved="check"` to check it on the data',
        )


#: The range a step hands on for an integer of 64 bits: half of the type's, so that twice the
#: value and one more fit. #5720 replaces it: the checker then hands on the ranges it proves.
_NO_OVERFLOW = (-(2**62), 2**62 - 1)


@dataclass(frozen=True)
class Provenance:
    """How a contracted result was made, kept so that a later contracted
    transformation (or an incremental view) can build on its guarantees.

    `body` is the result with every contracted or derived input replaced by a
    placeholder table; `assumptions` are what the proof of `body` assumed about
    each of its tables. The result satisfies `guarantees` whenever the base
    tables satisfy `external`: what a checked proof hands on to the request
    that reads its output, each postcondition over every result the
    reference allows, and each selected expression as TRUE on every row
    (`verified_holds_allowed`, `verified_selected_allowed` in
    `SubstraitLean/Statements.lean`, #4641 T1). `report` is the proof of this
    call alone."""

    transform: ContractedTransform
    body: ir.Table
    assumptions: dict[str, list[Condition]]
    guarantees: list[Condition]
    report: Report
    external: dict[str, list[Condition]]
    """Preconditions on base tables, of this transformation and every
    contracted transformation upstream."""
    unproved_links: list[str]
    """Preconditions on derived inputs that were checked on the data, or
    merely warned about, instead of proved, and runtime-checked
    postconditions of contracted transformations upstream."""
    checked: list[Condition] = field(default_factory=list)
    """The postconditions `on_unproved="check"` checks on the result's data
    because they were not proved: on a bound result when it is built, and in
    an incremental view on every state (`IncrementalView.checked`)."""
    policies: Policies = field(default_factory=dict)
    """For each precondition in `external`, by table and label, the
    `on_violation` of every transform that states it (None: unset)."""
    inputs: dict[str, str] = field(default_factory=dict)
    """The placeholders of `body` whose input is a table: by placeholder, the
    table's name. The report reads the placeholder; an incremental view reads
    the table (`IncrementalView.assumed`)."""
    doubles_before: bool = False
    """A step before this one, contracted or a plain function, may compute a
    double in the same expression (`_computes_doubles`). The report takes its
    columns for exact ones, as a table's are. Not the expression, which would
    keep the registry's entry of a step that returns its input (#4352)."""
    rounded_before: bool = False
    """The same of a double other than an aggregate's value, which the store
    may keep exactly."""
    upstream: tuple[Provenance, ...] = ()
    """The provenances of the contracted inputs computed in the same
    expression (not tables): an incremental view checks their reports too
    (`IncrementalView.assumed`, ruling 483 C4)."""

    @cached_property
    def ranges(self) -> dict[str, tuple[int, int]]:
        """What the next step may assume of the integers, by column: the range of Ibis's type where
        the plan's is wider, else `_NO_OVERFLOW`, or nothing. The checker proves each as it proves
        an `ensures`. Without one, `year() + 1` in the next step might overflow: the checker types
        an integer that it computes as 64 bits (#5685)."""
        if not self.report._proved:
            return {}
        held = self.report.output
        ints: dict[str, tuple[Any, Any]] = {
            c: (t, held[c])
            for c, t in self.body.schema().items()
            if t.is_integer() and c in held and held[c].is_integer()
        }
        out = self._proved_ranges(
            {
                c: (t.bounds.lower, t.bounds.upper)
                for c, (t, h) in ints.items()
                if t.nbytes < h.nbytes
            }
        )
        wide = {c: _NO_OVERFLOW for c, (_, h) in ints.items() if h.nbytes == 8 and c not in out}
        return out | self._proved_ranges(wide)

    def _proved_ranges(self, asked: dict[str, tuple[int, int]]) -> dict[str, tuple[int, int]]:
        conds = range_conditions(asked)
        if not conds:
            return {}
        report = self.transform._verify(
            self.body, self.assumptions, conds, "ranges", counterexamples=0
        )
        kept = [report._holds(e) for _, e in _paired(conds, report)]
        return {c: b for (c, b), ok in zip(asked.items(), kept, strict=True) if ok}

    @property
    def handed_on(self) -> list[Condition]:
        """The conditions the next step may assume: `guarantees` and `ranges`."""
        return [*self.guarantees, *range_conditions(self.ranges)]


def _checked_links(prov: Provenance) -> list[str]:
    """A result's runtime-checked postconditions, as seen downstream: checked
    on its own rows, they are nothing a consumer's state is checked for."""
    return [f"{prov.transform.name}: {_label(c)} was checked on data" for c in prov.checked]


# Keyed by identity: Ibis ops compare by structure, and an equal expression
# built independently has not been through the contract's checks.
_provenance: dict[int, tuple[weakref.ref[Node], Provenance]] = {}


def _lookup(op: Node) -> Provenance | None:
    entry = _provenance.get(id(op))
    return entry[1] if entry is not None and entry[0]() is op else None


def _register(op: Node, prov: Provenance) -> None:
    key = id(op)
    if prov.body.op() is op:
        # A body with no placeholder is the result itself, which the entry
        # would keep alive (#4352, M52): an equal copy holds only its inputs.
        prov = replace(prov, body=op.copy().to_expr())  # type: ignore[attr-defined]
    _provenance[key] = (weakref.ref(op, lambda _, reg=_provenance: reg.pop(key, None)), prov)


def provenance(table: ir.Table) -> Provenance | None:
    """The contract behind `table`, if a contracted transformation returned it."""
    return _lookup(table.op())


def _fused(prov: Provenance) -> list[Provenance]:
    """`prov` and every contract its expression computes from, transitively
    (`Provenance.upstream`). A result read from a table (a stored node, a
    view) is data, whatever chose it."""
    chain = [prov]
    for p in chain:
        for u in p.upstream:
            if all(u is not c for c in chain):
                chain.append(u)
    return chain


def _is_base(op: Node) -> bool:
    return isinstance(op, ops.UnboundTable | ops.DatabaseTable)


def _distinct(requires: Mapping[str, Sequence[Condition]], ensures: Sequence[Condition]) -> None:
    """Refuse two different conditions with one label on one input, or in
    `ensures` (`distinct_labels`)."""
    for t, cs in requires.items():
        distinct_labels(cs, f"the requires of {t!r}")
    distinct_labels(ensures, "ensures")


def _paired(conds: Sequence[Condition], report: Report) -> list[tuple[Condition, _Postcondition]]:
    """Each of `conds` with its postcondition in `report`, which keeps their
    order and leaves the observation out: by position, never by label, which
    two callables of one name share (#3087)."""
    return list(zip(_observation.split(conds)[1], report.ensures, strict=True))


def _widen(
    requires: Mapping[str, Sequence[Condition]], *more: Mapping[str, Sequence[Condition]]
) -> dict[str, list[Condition]]:
    """A copy of `requires` with each of `more` merged in (`_merge`)."""
    out = {t: list(cs) for t, cs in requires.items()}
    for extra in more:
        _merge(out, extra)
    return out


def _merge(into: dict[str, list[Condition]], extra: Mapping[str, Sequence[Condition]]) -> None:
    for t, cs in extra.items():
        have = into.setdefault(t, [])
        seen = {condition_key(h) for h in have}
        for c in cs:
            if (k := condition_key(c)) not in seen:
                seen.add(k)
                have.append(c)


@dataclass
class _Abstraction:
    """An expression with its contracted parts replaced by placeholder tables
    (assume-guarantee reasoning: a contracted result is only known by its
    guarantees)."""

    body: ir.Table
    assumptions: dict[str, list[Condition]]
    external: dict[str, list[Condition]]
    unproved_links: list[str]
    policies: Policies = field(default_factory=dict)
    output: Mapping[str, Any] | None = None
    """The input's column types for its placeholder, where `_link` proved them."""
    replaced: tuple[Node, ...] = ()
    """The operations replaced by placeholder tables, also one that `body`
    doesn't seem to read: a step in SQL may."""
    names: dict[str, Node] = field(default_factory=dict)
    """The operation behind each placeholder table that `body` reads."""
    ranges: dict[str, dict[str, tuple[int, int]]] = field(default_factory=dict)
    """`Provenance.ranges` of the contracted results, by placeholder."""


def _as_proved(schema: ibis.Schema, output: Mapping[str, Any]) -> ibis.Schema:
    """`schema` with each column nullable unless `output` (a `Report.output`)
    types it non-NULL. Ibis's type of a derived column says nothing: Ibis
    types `lag()` of a non-NULL column as non-NULL (#4326)."""
    return ibis.schema(
        {c: t.copy(nullable=getattr(output.get(c), "nullable", True)) for c, t in schema.items()}
    )


def step_table(name: str, seen: ibis.Schema, output: Mapping[str, Any]) -> ir.Table:
    """The table `name` that stands for a step's result, whose columns an expression sees at
    the types `seen`. It declares the types the step's plan gives (`output`, a
    `Report.output`), so a proof over it assumes no more than the step's values keep: Ibis
    types a product of decimals with too few places, and `p < 0.01` proved `p <= 0` of a
    `p` of 0.0005 (#5685)."""
    from sverify.ibis_substrait._base import AsIbis

    seen = _as_proved(seen, output)
    held = {c: output.get(c, t).copy(nullable=t.nullable) for c, t in seen.items()}
    table = ibis.table(held, name=name)
    moved = {c: AsIbis(table[c].op(), t).to_expr() for c, t in seen.items() if held[c] != t}  # type: ignore[abstract]
    return table.mutate(**moved) if moved else table


def _placeholder(op: Node, name: str, output: Mapping[str, Any] | None) -> Node:
    """The placeholder `name` of the step `op`, by its proof's output types."""
    prov = _lookup(op)
    schema = op.to_expr().schema()  # type: ignore[attr-defined]
    if output is None and prov is None:
        return ibis.table(schema, name=name).op()
    return step_table(name, schema, prov.report.output if output is None else output).op()  # type: ignore[union-attr]


def _merge_policies(into: Policies, extra: Policies) -> None:
    for t, by_label in extra.items():
        have = into.setdefault(t, {})
        for lab, ps in by_label.items():
            have.setdefault(lab, set()).update(ps)


def _abstract(
    expr: ir.Table,
    placeholders: Mapping[Node, tuple[str, list[Condition]]] | None = None,
    taken: set[str] | None = None,
    outputs: Mapping[Node, Mapping[str, Any]] | None = None,
) -> _Abstraction:
    """Replace `placeholders` (op -> table name and its assumptions) and every
    other contracted result inside `expr` by placeholder tables, of the
    types of the `outputs` given or their own proofs'."""
    placeholders = dict(placeholders or {})
    given = set(placeholders)
    taken = set(leaf_tables(expr)) | {n for n, _ in placeholders.values()} | (taken or set())
    for op in expr.op().find(lambda n: _lookup(n) is not None):
        prov = _lookup(op)
        if prov is not None and op not in placeholders and op is not expr.op():
            name = fresh(prov.transform.name, taken)
            taken.add(name)
            placeholders[op] = (name, prov.handed_on)
    mapping: dict[Node, Node] = {
        op: _placeholder(op, name, (outputs or {}).get(op))
        for op, (name, _) in placeholders.items()
    }
    root = expr.op()
    body: ir.Table = (mapping[root] if root in mapping else root.replace(mapping)).to_expr()  # type: ignore[attr-defined]
    used = set(leaf_tables(body))
    out = _Abstraction(body, {}, {}, [], replaced=tuple(placeholders))
    out.names = {name: op for op, (name, _) in placeholders.items() if name in used}
    for op, (name, conds) in placeholders.items():
        if name in used and conds:
            _merge(out.assumptions, {name: conds})
        if name in used and (made := _lookup(op)) and made.ranges:
            out.ranges[name] = made.ranges
        if name in used and op not in given and (prov := _lookup(op)):
            _merge(out.external, prov.external)
            _merge_policies(out.policies, prov.policies)
            out.unproved_links += prov.unproved_links + _checked_links(prov)
    return out


@dataclass
class ViewContract:
    """The contract of a (possibly composed) contracted expression, as seen by
    an incremental view: it `guarantees` its proved postconditions on every
    state whose base tables satisfy `requires`."""

    requires: dict[str, list[Condition]]
    guarantees: list[Condition]
    provenance: Provenance | None
    checked: list[Condition] = field(default_factory=list)
    """Postconditions that were not proved, which the view checks on every
    state (`on_unproved="check"`)."""
    not_null: list[str] = field(default_factory=list)
    """The columns the proved report shows never NULL (`Report.output`):
    they hold in every state, as `guarantees` do."""
    policies: Policies = field(default_factory=dict)
    """The `on_violation` the transforms set on each precondition in
    `requires` (`Provenance.policies`)."""
    semantics: str = "portable"
    """The profile the transformation was verified under (`Report.semantics`)."""
    deterministic: bool = False
    """The report proves the result determined up to row order and the members of
    a class (`Report.deterministic`), and no engine's own profile it was
    verified under leaves an option open: the model of each engine holds the same
    rows of it (that it matches the engine rests on tests,
    `docs/trusted-base.md`). False where no single report speaks for the view."""
    rows: Literal["sequence", "multiset"] = "multiset"
    """What the report's observation reads of the rows (`Report._rows`): their
    order only under a `rows="sequence"` lens. Where no single report speaks
    for the view, the view's state is the observation: a bag."""
    check_engine: Engine | None = None
    """Where the transformation runs its data checks (`transform(check_engine=)`);
    None: the pipeline's engine."""


def view_contract(expr: ir.Table, engine: str = "any engine") -> ViewContract:
    """Collect the base-table preconditions of every contracted
    transformation inside `expr`. Refuses preconditions on derived inputs that
    were checked on data instead of proved, as not proved
    (`UnverifiedRunError` on `engine`, ruling 492 A9): a view could not keep
    them true from base-table changes, so `unverified=True` does not lift it."""
    prov = _lookup(expr.op())
    if prov is not None:
        requires, unproved, policies = prov.external, prov.unproved_links, prov.policies
    else:
        inner = _abstract(expr)
        requires, unproved, policies = inner.external, inner.unproved_links, inner.policies
    if unproved:
        from sverify.report import UnverifiedRunError
        from sverify.routes import Route

        why = (
            "cannot maintain incrementally: conditions on derived inputs were "
            f"not proved ({'; '.join(unproved)}); state them in the `ensures` of the "
            "transformation that produces those inputs, so they are proved"
        )
        # The links are inside some contracted transform's provenance.
        found = [p for op in expr.op().find(lambda n: _lookup(n) is not None) if (p := _lookup(op))]
        report = (prov or found[0]).report
        det = report._engine_deterministic
        route = Route(engine, None, report.semantics, why, det, cls="refused")
        raise UnverifiedRunError(report, route)
    if per_key := [
        _label(c)
        for cs in requires.values()
        for c in cs
        if isinstance(c, _RowsPer | _NonOverlapping)
    ]:
        raise ValueError(
            "cannot maintain incrementally: batches are not checked against rows_per or "
            "non_overlapping yet "
            f"(#219): {', '.join(per_key)}"
        )
    return ViewContract(
        {t: list(cs) for t, cs in requires.items()},
        list(prov.guarantees) if prov else [],
        prov,
        list(prov.checked) if prov else [],
        proved_not_null(prov.report) if prov and prov.report._proved else [],
        {t: {lab: set(ps) for lab, ps in by.items()} for t, by in policies.items()},
        semantics=prov.report.semantics if prov else "portable",
        # The report's flag speaks of its contracted inputs too
        # (`_with_upstream_choices`), its engine's open options of its own body.
        deterministic=prov is not None
        and prov.report.deterministic
        and not any(p.report._own_open for p in _fused(prov)),
        rows=prov.report._rows if prov else "multiset",
        check_engine=prov.transform.check_engine if prov else None,
    )


def register_view(table: ir.Table, contract: ViewContract) -> None:
    """Let contracted transformations that read a materialized view `table`
    build on the guarantees of the expression it materializes."""
    if contract.provenance is not None:
        _register(table.op(), contract.provenance)


def _declared_schemas(
    fn: Callable[..., Any], schemas: Mapping[str, Any] | None
) -> dict[str, ibis.Schema] | None:
    """`transform(schemas=)` as `ibis.Schema`s, once, at decoration: it names
    only parameters of `fn` and gives each of them (a missing or unknown
    parameter is a `TypeError`, as in `requires`)."""
    if schemas is None:
        return None
    params = list(inspect.signature(fn).parameters)
    if (unknown := [k for k in schemas if k not in params]) or (
        missing := [p for p in params if p not in schemas]
    ):
        raise TypeError(
            f"schemas of {fn.__name__} must name each parameter {params}; "
            + (f"unknown: {unknown}" if unknown else f"missing: {missing}")
        )
    return {k: v if isinstance(v, ibis.Schema) else ibis.schema(v) for k, v in schemas.items()}


class ContractedTransform:
    """A transformation with a contract; see `transform`.

    Call it like the function it wraps. Called on Ibis tables, it returns the
    same Ibis expression, after proving the contract. Called on sources
    (`sverify.io`) or nodes, it returns a `sverify.Node`, whose contract is
    checked when it is built. It keeps the wrapped function's name and
    docstring.

    Attributes:
        name: The wrapped function's name; also the name of the nodes it
            builds.
    """

    def __init__(
        self,
        fn: Callable[..., ir.Table],
        *,
        requires: Mapping[str, Sequence[Condition]] | Sequence[Condition] | None = None,
        ensures: Sequence[Condition] = (),
        on_unproved: OnUnproved = "error",
        check_requires: bool = True,
        check_engine: Engine | None = None,
        semantics: Semantics | None = None,
        on_inferred: OnInferred = "error",
        on_violation: Policy | None = None,
        schemas: Mapping[str, Any] | None = None,
    ):
        if on_unproved == "check" and any(isinstance(c, _Threshold) for c in ensures):
            raise TypeError(
                'transform: a threshold is checked by its proof, and on_unproved="check" would '
                "check its strict condition on the data, where rows may break it"
            )
        self.fn, self.ensures = fn, expand_keys(ensures)
        self.schemas: dict[str, ibis.Schema] | None = _declared_schemas(fn, schemas)
        """The input schemas the decorator declares (`transform(schemas=)`),
        by parameter name; None when it declares none. `sverify check`
        proves the contract on them when the file never applies it."""
        _check_options(on_unproved, on_inferred, on_violation, check_requires)
        self.on_violation: Policy | None = on_violation
        """What a refresh does with a batch of a source that breaks this
        transform's preconditions; None: the source's setting."""
        self.on_inferred = on_inferred
        """What an inferred precondition does (`transform(on_inferred=)`)."""
        self.on_unproved, self.check_requires = on_unproved, check_requires
        self.semantics = None if semantics is None else _checked_semantics(semantics)
        """The profile the contract is proved under (`transform(semantics=)`);
        None: inferred from each body's `sv.sql` steps, as `verify` infers it."""
        self.check_engine = check_engine
        """The engine the preconditions are checked on, or None for the
        run's (`transform(check_engine=)`)."""
        self.name: str = fn.__name__
        self.signature = inspect.signature(fn)
        """The wrapped function's signature."""
        self.requires: dict[str, Sequence[Condition]] = requires_by_input(
            requires, list(self.signature.parameters), "parameter", TypeError
        )
        """The preconditions, by parameter name."""
        _distinct(self.requires, self.ensures)
        self.report: Report | None = None
        """The `Report` of the proof of the postconditions in the last call,
        or None before the first call: the report of this transform, as a
        node's `report` is the node's."""
        # The name and docstring only: a stacked transform's own attributes
        # (`ensures`, `requires`, `fn`) are not copied over this one's (#4502 Z6).
        functools.update_wrapper(self, fn, updated=())

    def to_substrait(
        self,
        format: Literal["json", "binary"] = "json",
        *,
        shims: Literal["apply", "annotate", "refuse"] = "apply",
    ) -> str | bytes:
        """The verified plan of the last call, with its contract as
        metadata: `Report.to_substrait` of `report`. A call proves the
        contract for its inputs' schemas, so call the transform first, on
        tables, sources or nodes; `Node.to_substrait` exports a node.

        Args:
            format: `"json"` (protobuf JSON, a string) or `"binary"` (the
                serialized `substrait.Plan`).
            shims: What to do at a spec gap the proof depends on (see
                `Report.to_substrait`).

        Returns:
            The plan, as protobuf JSON or bytes.

        Raises:
            sverify.errors.ExportError: The transform has not been called
                yet, its report is not proved, or the plan has no
                conforming Substrait form that keeps the proof.
        """
        from sverify.substrait_export import ExportError

        if self.report is None:
            raise ExportError(
                f"{self.name} has not been called yet: call it on tables, sources or "
                "nodes first, which proves its contract for their schemas"
            )
        return self.report.to_substrait(format, shims=shims)

    def _verify(
        self,
        body: ir.Table,
        assumptions: Mapping[str, Sequence[Condition]],
        ensures,
        tag: str,
        inputs: Collection[str] = (),
        infer: bool = False,
        unread: Mapping[str, ibis.Schema] | None = None,
        counterexamples: int | None = None,
    ) -> Report:
        """Prove `ensures` of `body`, inferring bounds on the tables in
        `inputs` with `infer` (`infer_bounds`). `unread` holds the schemas
        of inputs `body` does not read that a condition names, such as the
        target of `references()` (#3132)."""
        _refuse_context_named(leaf_tables(body))
        params = [
            p for p in body.op().find(ops.ScalarParameter) if isinstance(p, ops.ScalarParameter)
        ]
        if params:
            # Ibis's SQL compiler raises a bare KeyError on them (#440, IB-14).
            names = ", ".join(f"ibis.param({p.dtype})" for p in params)
            name = getattr(self.fn, "__name__", "the transformation")
            raise TypeError(
                f"{name} uses {names}: a transformation does not bind "
                "parameters yet (#354). Prove it for given values with "
                "sv.verify(expr, params={param: value}), or write the values as "
                "ibis.literal(...)"
            )

        inputs = frozenset(inputs)
        budget = _counterexamples(counterexamples)
        # No cache of its own: each call builds its request, and the checker's
        # answers are cached by the bytes sent and the checker in use
        # (`run_checker`), so a call sees the engines and checker of now and
        # its report is its own (ruling 482, F2).
        return infer_bounds(
            body,
            requires=assumptions,
            ensures=ensures,
            tables=dict(unread) if unread else None,
            counterexamples=budget,
            params=[],
            infer=infer,
            inputs=inputs,
            semantics=self._semantics(body),
            # Only the postconditions' proof needs the user's bounds; the
            # links' and conditions' proofs infer as before.
            on_inferred=self.on_inferred if tag == "ensures" else "ignore",
        )

    def _table_inputs(self, inputs: Mapping[str, Any]) -> Iterator[tuple[str, ir.Table]]:
        """The tables among the bound arguments, by parameter: each table of
        a `*args` under its name, each of a `**kwargs` under its keyword, so
        that `requires` reach them as they reach a plain parameter (#4502 Z5)."""
        for param, value in inputs.items():
            kind = self.signature.parameters[param].kind
            if kind is inspect.Parameter.VAR_POSITIONAL:
                pairs = [(param, v) for v in value]
            elif kind is inspect.Parameter.VAR_KEYWORD:
                pairs = list(value.items())
            else:
                pairs = [(param, value)]
            yield from ((p, v) for p, v in pairs if isinstance(v, ir.Table))

    def _check_on_data(
        self,
        table: ir.Table,
        param: str,
        conds: Sequence[Condition],
        found: list[Discharged],
        semantics: str,
        contract: Mapping[str, Any] | None = None,
    ) -> bool:
        """Establish preconditions on a bound input, from its metadata where
        possible (`discharge`), adding how to `found`; False if it is not bound.
        The type that Ibis gives a column that another backend computes is no metadata.
        The conditions mean what they meant under `semantics` (#4623). With
        the checked request `contract`, each row precondition runs as its
        checked plan; a link's check has none until slice 7 (ruling 482, H8)."""
        if not is_bound(table):
            return False
        found += discharge(
            table,
            param,
            conds,
            self.check_engine,
            None if _computed_elsewhere(table) else table_facts(table),
            f"row(s) of {param}",
            semantics,
            contract,
        )
        return True

    def _refuse_text_times(
        self,
        values: Sequence[ir.Table],
        body: ir.Table,
        report: Report | None,
        requires: Mapping[str, Sequence[Condition]],
        ensures: Sequence[Condition],
        unread: Mapping[str, ibis.Schema] | None = None,
    ) -> None:
        """Refuse a timestamp or a time of day anywhere in the proof of `body`, where `values`
        read a table on a backend of the caller's that keeps those as text, as SQLite does
        (#6982, ruling 686 K): it compares the texts, and one time has several. Not a check of
        the data, so `check_requires=False` doesn't skip it. Without a `report`, before the
        proof, only what `body` and the conditions read and compute is known."""
        tables = [t for v in values for t in _callers_tables(v)]
        if not tables:
            return
        mentioned = _mentioning(body, requires, ensures)
        schemas = {**leaf_tables(body), **(unread or {})}
        columns = (c for s in schemas.values() for c, t in s.items() if mentioned(c) and is_time(t))
        from sverify.ibis_substrait import SQLModel

        op: Any = body.op()
        computed = any(is_time(v.dtype) for v in op.find(ops.Value))
        computed |= any(step_names_time(s.query, s.dialect) for s in op.find(SQLModel))
        # The plans say it of a SQL step and of the conditions.
        column = next(columns, None)
        planned = report is not None and names_time(report._checked_request(), schemas)
        if column is None and not computed and not planned:
            return
        for backend in {id(b): b for b in map(ibis.get_backend, tables)}.values():
            if keeps_times_as_text(backend):
                what = f"reads {column}" if column else "computes or names one"
                raise _Unsupported(
                    f"{self.name}: {backend.name} keeps a timestamp or a time of day as text and "
                    "compares the text, where one time has several, so a proof doesn't hold "
                    f"there. {self.name} {what}. Read the tables into sverify.connect() and run "
                    "it on DuckDB, or keep the column as text or as a number"
                )

    def _refuse_collations(
        self,
        body: ir.Table,
        replaced: Mapping[str, Node],
        requires: Mapping[str, Sequence[Condition]],
        ensures: Sequence[Condition],
    ) -> None:
        """Refuse text that `body` reads on a backend of the caller's that compares it by a
        collation (`check_collations`), in a table or in a query that `replaced` has behind a
        placeholder. A column that is only handed on is compared by nothing, and passes (ruling
        686 M3). Not a check of the data, so `check_requires=False` doesn't skip it."""
        from sverify.ibis_substrait._base import leaves
        from sverify.ibis_substrait.prune import computes_with
        from sverify.ibis_substrait.relations import SQLModel

        held = {op.name: op for op in body.op().find(ops.InMemoryTable)}  # type: ignore[attr-defined]
        inputs: dict[str, Any] = {**leaves(body.op()), **held, **replaced}
        tables = {n: t for n, op in inputs.items() if (t := _callers(op.to_expr())) is not None}
        if not tables:
            return
        read = _condition_names(body, requires, ensures)
        if read is not None:
            # A `references` compares with the columns of the other table too.
            every = [*ensures, *(c for cs in requires.values() for c in cs)]
            read.update(o for c in every if isinstance(c, _References) for o in c.others)
        compared = None if read is None else computes_with(body, read)
        # Any other text has the session's collation: one that the body computes, where a step in
        # SQL holds its texts unseen, or one of a condition, which is counted there too.
        schemas, output = leaf_tables(body), dict(body.schema().items())
        own = (
            bool(body.op().find(SQLModel))
            or _computes_text(body.op())
            or any(
                _makes_text(c, dict(schemas.get(t, {}).items()))
                for t, cs in requires.items()
                for c in cs
            )
            or any(_makes_text(c, output) for c in ensures)
        )
        for table in tables.values():
            used = [c for c in table.columns if compared is None or c in compared]
            if own or any("string" in str(table[c].type()) for c in used):
                check_collations(table, used)

    def _check_ranges(
        self,
        body: ir.Table,
        requires: Mapping[str, Sequence[Condition]],
        ensures: Sequence[Condition] = (),
    ) -> None:
        """Refuse a table that `body` reads on an Ibis backend of the caller's with a value
        outside the range that the proof takes from its column's type (#6890, ruling 686
        C5): the read's check of an `sverify.connect()` table (`check_values`), of the
        columns that the plan or a condition mentions."""
        if tables := _callers_tables(body):
            mentioned = _mentioning(body, requires, ensures)
            for table in tables:
                check_values_there(table, [c for c in table.columns if mentioned(c)])

    def _check_computed(
        self,
        result: ir.Table,
        abstraction: _Abstraction,
        requires: Mapping[str, Sequence[Condition]],
        ensures: Sequence[Condition],
    ) -> None:
        """`_check_ranges` for the inputs of `result` that are queries on such a backend: the
        columns they compute, against the types that the proof gives their placeholder tables
        (#6898, ruling 686 F)."""
        queries = {
            name: op
            for name, op in abstraction.names.items()
            if is_bound(query := op.to_expr()) and connection_of(query) is None  # type: ignore[attr-defined]
        }
        if not queries:
            return
        # A placeholder gives each of its columns the proof's type, used or not: the names are
        # read over plain tables in its place.
        plain: dict[Node, Node] = {
            op: ops.UnboundTable(name=name, schema=op.schema)  # type: ignore[attr-defined]
            for name, op in abstraction.names.items()
        }
        mentioned = _mentioning(result.op().replace(plain).to_expr(), requires, ensures)
        types = leaf_tables(abstraction.body)
        for name, op in queries.items():
            query = op.to_expr()  # type: ignore[attr-defined]
            # A table's own column is checked there.
            computed = [c for c in query.columns if mentioned(c) and _read_type(op, c) is None]
            if computed:
                check_values_there(query, computed, {c: types[name][c] for c in computed})

    def _warn_assumed(self, value: ir.Table, report: Report, stacklevel: int) -> None:
        """Warn where `report` assumes that a sum fits or a double stays finite, and `value`
        reads a table on an Ibis backend of the caller's: sverify runs no plan there, so nothing
        checks it (ruling 686 D4)."""
        if not report.assumed or not (tables := _callers_tables(value)):
            return
        named = ", ".join(dict.fromkeys(map(str, report.assumed)))
        where = ibis.get_backend(tables[0]).name
        cap = "" if all(i.kind != "SUM overflow" for i in report.assumed) else " and a row cap"
        warnings.warn(
            _SverifyWarning(
                f"{self.name}: the proof assumes that this does not happen: {named}. sverify "
                f"does not run the query on {where}, your own connection, so nothing checks it "
                f"there. Bounds on the inputs{cap} in `requires` remove the assumption; so does "
                "reading the tables into sverify.connect() and running the report there"
            ),
            stacklevel=stacklevel + 1,
        )

    def _semantics(self, body: Transform) -> Semantics:
        """The semantics `body` is verified under: the transformation's, or
        where it states none, the one its input names (`_expr_semantics`)."""
        return _expr_semantics(body) if self.semantics is None else self.semantics

    def _link(
        self,
        param: str,
        value: ir.Table,
        conds: list[Condition],
        found: list[Discharged],
        entry: Collected | None = None,
        counterexamples: int | None = None,
    ) -> _Abstraction:
        """Discharge this transformation's preconditions on a derived input by
        proving them from what produced it (assume-guarantee composition).
        Returns, as `assumptions`, what may be assumed about the input."""
        prov = _lookup(value.op())
        if prov is not None:
            inner = _Abstraction(
                prov.body,
                prov.assumptions,
                prov.external,
                list(prov.unproved_links) + _checked_links(prov),
                prov.policies,
            )
            known = prov.handed_on
        else:
            # A plain Ibis expression guarantees nothing by itself, but its
            # obligations may still follow from its operations.
            inner, known = _abstract(value), []
            # Before the check of the rows, which finds the text and asks to filter it out.
            self._refuse_text_times([value], inner.body, None, inner.assumptions, conds)
            self._refuse_collations(inner.body, {}, inner.assumptions, conds)
            if self.check_requires:
                self._check_ranges(inner.body, inner.assumptions)
        if _computed_elsewhere(value):
            # Nothing is proved of it: it is an input like a table, whose conditions are checked
            # on the data and whose values `_check_computed` holds to their types (ruling 686 N1).
            if prov is not None:
                self._refuse_text_times([value], inner.body, None, inner.assumptions, conds)
            return _Abstraction(
                value,
                {param: conds},
                inner.external,
                inner.unproved_links + [f"{self.name}: {_label(c)} on {param}" for c in conds],
                inner.policies,
                {c: t.copy(nullable=True) for c, t in value.schema().items()},
            )
        have = {condition_key(k) for k in known}
        needed = [c for c in conds if condition_key(c) not in have]
        # The placeholder's dates and timestamps are taken to lie in the
        # calendar, which a computed column need not: the producer proves it.
        calendar = _in_calendar(value.schema())
        needed += [c for c in calendar.values() if condition_key(c) not in have]
        if nested := [
            c
            for c, t in value.schema().items()
            if _nested_calendar(t) and not _passes_through(inner.body, c)
        ]:
            # The checker grants a list's elements and a struct's fields the
            # calendar too, and no condition states it of them yet (ruling 477).
            report = self._verify(inner.body, inner.assumptions, [], f"link {param}")
            producer = prov.transform.name if prov is not None else "its expression"
            error = CompositionError(report, self.name, param, producer, [])
            error.args = (
                f"{self.name} reads {', '.join(nested)} of {param!r}, computed dates or "
                "timestamps inside a list or a struct, and takes them to lie in "
                f"{CALENDAR}; sverify cannot yet state that of nested values. Pass "
                "the base column through, or make the producer's result a stored node",
            )
            raise error
        out = _Abstraction(
            value, {param: known + needed}, inner.external, inner.unproved_links, inner.policies
        )
        # A plain expression's placeholder is non-NULL where its plan is
        # proved so, never by Ibis's type alone (#4326).
        # Its types are its plan's too, wherever it computes one (#5685).
        typed = prov is None and any(
            not t.nullable or not _passes_through(inner.body, c) for c, t in value.schema().items()
        )
        if not needed and not typed:
            return out
        # Proved under the producer's observation: what it ignores of its
        # output (doubles within a tolerance, say) is no more than the
        # producer guarantees, so a requirement resting on it is not proved
        # by the link (#4623).
        seen = _observation.split(prov.transform.ensures)[0] if prov is not None else None
        try:
            report = self._verify(
                inner.body,
                inner.assumptions,
                needed if seen is None else [seen, *needed],
                f"link {param}",
                counterexamples=counterexamples,
            )
        except _Unsupported:
            # sverify can't read the expression, a call of `hash()` say. Its types are
            # then Ibis's, except a decimal's, which may be too small (#5685).
            decimals = {
                c: _read_type(inner.body.op(), c)
                for c, t in value.schema().items()
                if "decimal" in str(t)
            }
            if needed or None in decimals.values():
                raise
            out.output = decimals
            return out
        if prov is None:
            out.output = report.output
            self._refuse_text_times([value], inner.body, report, inner.assumptions, needed)
            self._warn_assumed(value, report, stacklevel=4)
        # `portable`, as the report's verdict: a proof that rests on what the
        # observation ignores is no guarantee (#4471).
        unproved = [c for c, e in _paired(needed, report) if not report._holds(e)]
        if not unproved:
            return out
        out.unproved_links += [f"{self.name}: {_label(c)} on {param}" for c in unproved]
        if prov is None:
            # Like a base table: checked on the data when it is bound, else assumed.
            if self.check_requires:
                self._check_on_data(value, param, unproved, found, report._verified_under)
            return out
        error = CompositionError(
            report, self.name, param, prov.transform.name, [_label(c) for c in known]
        )
        failed = {condition_key(c) for c in unproved}  # `==` of two Ibis conditions is no bool
        if cols := [c for c, cond in calendar.items() if condition_key(cond) in failed]:
            error.args = (
                f"{error}. For {', '.join(cols)}: that is {CALENDAR}, "
                "which a computed one may leave",
            )
        if self.on_unproved == "warn":
            warnings.warn(UnprovedWarning(_warning_text(error), report), stacklevel=4)
        elif self.on_unproved == "check" and self._check_on_data(
            value, param, unproved, found, report._verified_under
        ):
            pass
        elif entry is not None:
            entry.links.append(error)
        else:
            raise error
        return out

    def _pipe_args(self, chained: Any, inputs: Mapping[str, Any]) -> tuple[tuple, dict[str, Any]]:
        """How `Node.pipe` passes the chained node and the keyword inputs:
        the chained node in the first parameter, the rest by keyword."""
        return _pipe.bind(self, chained, inputs)

    def __call__(self, *args, **kwargs) -> Any:
        """Build the result and prove the contract.

        When an input is a source (`sverify.io`) or a node, the result is a
        `sverify.Node`. The contract is checked then, on placeholder tables
        with the inputs' schemas: the postconditions are proved, and a
        precondition on another node's result must follow from what that
        node guarantees. Preconditions on sources are checked on the data
        when the node is refreshed, and then on every batch.

        Otherwise the result is the Ibis expression the wrapped function
        returns. Inputs bound to a backend have their preconditions checked
        on the data (or proved from table metadata); results of other
        contracted transformations have them proved from those
        transformations' guarantees. Then the postconditions are proved.

        Args:
            *args: The wrapped function's positional arguments: Ibis tables,
                or sources and nodes (not a mix of both).
            **kwargs: The wrapped function's keyword arguments, likewise.

        Returns:
            A `sverify.Node` if an input is a source or a node, else the Ibis
            table expression the wrapped function returns.

        Raises:
            PreconditionError: A bound input's data violates a precondition.
            CompositionError: A precondition on another contracted
                transformation's result does not follow from its guarantees.
            VerificationError: A postcondition, or the absence of runtime
                errors, could not be proved (with `on_unproved="error"`, or
                with `"check"` when the result is neither bound nor a
                node).
            PostconditionError: With `on_unproved="check"`, an unproved
                postcondition fails on the output data of a bound result. A
                node's are checked at every refresh instead
                (`sverify.Node.refresh`).
            TypeError: Sources or nodes are mixed with Ibis tables.
            ValueError: The node would read two tables of the same name.
        """
        if _hooks.wants_node(args, kwargs):
            return _hooks.nodes().derive(self, args, kwargs)
        return self._build(args, kwargs, node=False)[0]

    def verify(
        self,
        *inputs: Any,
        tables: Mapping[str, Any] | None = None,
        counterexamples: int | None = None,
        **named: Any,
    ) -> Report:
        """Prove the contract for the input schemas, and return the report
        without raising and without reading data.

        `doubled.verify(tables={"orders": schema})` is `doubled(orders)` on
        an unbound table of that schema: the postconditions are proved, the
        needed preconditions inferred, and the report kept in `report`. An
        unproved contract does not raise `VerificationError`, a bound table
        stands for its schema (its data is not read, so `requires` is not
        checked on it), and `on_unproved` does not apply. An editor, a test
        or a CI step reads the report (`Report.verdict`, `Report.needs`).
        With no input, it proves the contract for the schemas the transform
        declares (`transform(schemas=)`), as `sverify check` does.

        Args:
            *inputs: The inputs, positionally: Ibis tables, `ibis.Schema`s, or
                mappings from column name to type (`{"id": "int64"}`).
            tables: The inputs by parameter name, likewise, as `sv.verify`
                and `sv.sql` take theirs (#4942). An input may be named
                `counterexamples` or `tables`.
            counterexamples: Inputs tried per unproved postcondition for one
                that breaks it (`sverify.counterexample`); 0 skips the
                search. Default: `default_counterexamples()`, as a call uses.

        Returns:
            The `Report` of the proof.

        Raises:
            TypeError: An input is given by keyword (pass `tables=`), the
                inputs do not match the function's parameters, one is no
                table or schema (a source or a node: check the transform on
                its `schema` instead), or, with no input, one has neither a
                declared schema nor a default.
        """
        if named:
            raise TypeError(
                f"{self.name}.verify takes its inputs by position or as "
                f"tables={{name: schema}}, not by keyword: {', '.join(named)}"
            )
        if not inputs and tables is None:
            tables = self._declared_inputs()
        args, kwargs = self._placed(inputs, tables or {})
        given = self.signature.bind(*args, **kwargs).arguments
        bound = self._bound(args, kwargs)
        for name, value in bound.arguments.items():
            if name not in given and not isinstance(value, ir.Table):
                continue  # a default that is no input: the function's own
            if isinstance(value, ir.Table):
                value = value.schema()
            if isinstance(value, Mapping) and not isinstance(value, ibis.Schema):
                value = ibis.schema(value)
            if not isinstance(value, ibis.Schema):
                raise TypeError(
                    f"{self.name}.verify: {name} must be an Ibis table or a schema, "
                    f"not {type(value).__name__}"
                )
            bound.arguments[name] = ibis.table(value, name=name)
        try:
            # This call's report, not `self.report`, which a call made at the
            # same time may have set since (#4502 Z7).
            return self._build(
                bound.args,
                bound.kwargs,
                node=False,
                raise_unproved=False,
                counterexamples=counterexamples,
            )[1]
        except _VerificationError as e:  # from a link of a composed input
            self.report = e.report
            return e.report

    def _declared_inputs(self) -> dict[str, Any]:
        """The schemas `transform(schemas=)` declares (each input's, when
        any), for `verify()` with no input. Without them, every input must
        have a default."""
        if self.schemas is not None:
            return dict(self.schemas)
        P = inspect.Parameter
        missing = [
            p
            for p, v in self.signature.parameters.items()
            if v.default is P.empty and v.kind not in (P.VAR_POSITIONAL, P.VAR_KEYWORD)
        ]
        if missing:
            raise TypeError(
                f"{self.name}.verify() has no schema for {', '.join(missing)}: pass the "
                "inputs, or declare their schemas with transform(schemas=...)"
            )
        return {}

    def _placed(
        self, inputs: Sequence[Any], tables: Mapping[str, Any]
    ) -> tuple[list[Any], dict[str, Any]]:
        """`inputs` by position and `tables` by name, as a call passes them:
        an input that only takes a position comes in its place."""
        params = self.signature.parameters
        unknown = [t for t in tables if t not in params]
        if unknown:
            raise TypeError(
                f"{self.name} has no input {', '.join(map(repr, unknown))}; "
                f"it reads {', '.join(params)}"
            )
        args, kwargs = list(inputs), {}
        for i, (p, v) in enumerate(params.items()):
            if p not in tables:
                continue
            if i < len(inputs):
                raise TypeError(f"{self.name}.verify: {p} is given by position and in tables")
            if v.kind is inspect.Parameter.POSITIONAL_ONLY:
                if i != len(args):
                    raise TypeError(f"{self.name}.verify: give {p} by position")
                args.append(tables[p])
            else:
                kwargs[p] = tables[p]
        return args, kwargs

    def _bound(self, args: Sequence[Any], kwargs: Mapping[str, Any]) -> inspect.BoundArguments:
        """The call's arguments by parameter, a defaulted one among them: an
        input the function takes by default is an input like the others, its
        `requires` checked (#4475)."""
        bound = self.signature.bind(*args, **kwargs)
        bound.apply_defaults()
        return bound

    def _build(
        self,
        args: Sequence[Any],
        kwargs: Mapping[str, Any],
        *,
        node: bool,
        raise_unproved: bool = True,
        counterexamples: int | None = None,
    ) -> tuple[ir.Table, Report]:
        """The result and its proof. A `node` result (`nodes.derive`, on
        placeholder tables) has its runtime-checked postconditions checked
        at every refresh instead of now."""
        inputs = self._bound(args, kwargs).arguments
        found: list[Discharged] = []
        entry = None
        if (collected := COLLECTING.get()) is not None:
            entry = Collected(self, node)
            collected.append(entry)
        result = self.fn(*args, **kwargs)
        if isinstance(result, ir.Table) and (
            _lookup(result.op()) is not None
            or any(isinstance(v, ir.Table) and v.op() is result.op() for v in inputs.values())
        ):
            # An input, or another transform's result, returned as it is: a
            # result of its own, so this proof keys no other's (#4498).
            result = result.select(*result.columns)
        # Each function condition is read once, here, over its table's schema
        # (#4325): the cached proof's key, the proof, the checks on the data and
        # the guarantees a consumer assumes all state that one value.
        ensures = [freeze(c, result.schema(), None) for c in self.ensures]
        placeholders: dict[Node, tuple[str, list[Condition]]] = {}
        base: dict[str, list[Condition]] = {}
        bound_inputs: dict[str, tuple[str, ir.Table]] = {}
        # Placeholders of plain expressions (a memtable, a filtered table):
        # their preconditions are checked on the data like a base table's.
        plain: dict[str, tuple[str, ir.Table]] = {}
        external: dict[str, list[Condition]] = {}
        policies: Policies = {}
        unproved_links: list[str] = []
        table_params: dict[str, str] = {}  # placeholder table -> the parameter
        # The bound base inputs to check on the data once the proof is in.
        on_data: list[tuple[ir.Table, str, list[Condition]]] = []
        outputs: dict[Node, Mapping[str, Any]] = {}
        taken = set(leaf_tables(result))
        for param, value in self._table_inputs(inputs):
            op = value.op()
            outside = _is_base(op) and _lookup(op) is None
            read_as = op.name if outside else param  # type: ignore[attr-defined]
            conds = [freeze(c, value.schema(), read_as) for c in self.requires.get(param, ())]
            if outside:
                # Data from outside: checked when bound to a backend.
                _refuse_replaced(value, param)
                _merge(base, {op.name: conds})  # type: ignore[attr-defined]
                bound_inputs.setdefault(op.name, (param, value))  # type: ignore[attr-defined]
                if self.check_requires and is_bound(value):
                    on_data.append((value, param, conds))
                continue
            link = self._link(param, value, conds, found, entry, counterexamples)
            if self.check_requires and _computed_elsewhere(value):
                on_data.append((value, param, conds))
            _merge(external, link.external)
            _merge_policies(policies, link.policies)
            unproved_links += link.unproved_links
            if link.output is not None:
                outputs[op] = link.output
            if op in placeholders:  # the same input under two parameters
                name, assumed = placeholders[op]
                _merge({name: assumed}, {name: link.assumptions[param]})
            else:
                prov = _lookup(op)
                name = fresh(prov.transform.name if prov else param, taken)
                taken.add(name)
                placeholders[op] = (name, link.assumptions[param])
                table_params[name] = param
                if prov is None or _computed_elsewhere(value):
                    plain[name] = (param, value)
        abstraction = _abstract(result, placeholders, taken, outputs)
        assumptions = {**abstraction.assumptions}
        _merge(assumptions, base)
        # A table the transform takes but does not read, that a `references()`
        # names or that has a precondition of its own (#6013).
        read = leaf_tables(abstraction.body)
        named = {c.table for cs in assumptions.values() for c in cs if isinstance(c, _References)}
        named |= {t for t, cs in assumptions.items() if cs}
        unread = {
            t: value.schema()
            for t, (_, value) in bound_inputs.items()
            if t in named and t not in read
        }
        report = self.report = self._verify(
            abstraction.body,
            assumptions,
            ensures,
            "ensures",
            {*base, *plain},
            self.on_inferred != "off",
            unread,
            counterexamples,
        )
        inputs_read = [value for _, value in bound_inputs.values()]
        self._refuse_text_times(
            [result, *inputs_read], abstraction.body, report, assumptions, ensures, unread
        )
        # Also one that only a postcondition's `references()` names: its check joins it.
        beside = {*unread, *(c.table for c in ensures if isinstance(c, _References))}
        behind = {
            **abstraction.names,
            **{t: bound_inputs[t][1].op() for t in beside if t in bound_inputs},
        }
        self._refuse_collations(abstraction.body, behind, assumptions, ensures)
        if self.check_requires:
            self._check_ranges(abstraction.body, assumptions, ensures)
            self._check_computed(result, abstraction, assumptions, ensures)
        # The bound inputs' preconditions, checked on the data by the plans the
        # checker read, so after the proof, and before an unproved proof
        # raises: data that breaks one is still the error (ruling 482, H2).
        for value, param, conds in on_data:
            self._check_on_data(
                value, param, conds, found, report._verified_under, report._checked_request()
            )
        # Inferred bounds on the inputs are preconditions like the rest:
        # checked on the data (or proved from metadata) and passed on,
        # before any check on the output reads them.
        for t, conds in report._inferred.items():
            _merge(assumptions, {t: conds})
            if t in plain:
                param, value = plain[t]
                unproved_links += [f"{self.name}: {_label(c)} on {param}" for c in conds]
            else:
                _merge(base, {t: conds})
                param, value = bound_inputs[t]
            if self.check_requires:
                self._check_on_data(
                    value, param, conds, found, report._verified_under, report._checked_request()
                )
        # This call's report, with what the call adds to the proof's.
        report = self.report = _with_upstream_choices(
            replace(
                report,
                # The context a step's SQL reads (`CURRENT_DATE`), which a run
                # and `Node.to_sql` bind, as `verify` records it (#4501).
                _context=report._context or _context_of(abstraction.body),
                preconditions=found or report.preconditions,
                _table_params={**{t: p for t, (p, _) in bound_inputs.items()}, **table_params},
                _handed_on=abstraction.ranges,
            ),
            result,
        )
        checked: list[Condition] = []
        if not report._proved and raise_unproved:
            # Runtime errors cannot be checked on the data beforehand: in
            # "check" mode the engine raises them if they happen.
            if self.on_unproved == "check" and (node or is_bound(result)):
                checked = [c for c, e in _paired(ensures, report) if not report._holds(e)]
                report = self.report = _marked_checked(report)
                for c in [] if node else checked:
                    if n := violations(result, c, self.check_engine):
                        raise _PostconditionError(f"{n} output row(s) violate {_label(c)}")
            elif entry is not None:
                pass  # collected: the caller reads the report
            elif self.on_unproved == "warn":
                error = _VerificationError(report)
                warnings.warn(UnprovedWarning(_warning_text(error), report), stacklevel=3)
            else:
                raise _VerificationError(report)
        self._warn_assumed(result, report, stacklevel=3)
        if entry is not None:
            entry.report = report
            entry.params = {t: p for t, (p, _) in {**bound_inputs, **plain}.items()}
        _merge(external, abstraction.external)
        _merge(external, base)
        _merge_policies(policies, abstraction.policies)
        _merge_policies(
            policies,
            {t: {_label(c): {self.on_violation} for c in cs} for t, cs in base.items()},
        )
        before = [op for op in abstraction.replaced if not isinstance(op, ops.PhysicalTable)]
        _register(
            result.op(),
            Provenance(
                transform=self,
                body=abstraction.body,
                assumptions=assumptions,
                # As proved: a consumer assumes what was proved, whatever
                # state a function captured (#4470).
                guarantees=[c for c, e in _paired(ensures, report) if report._holds(e)],
                report=report,
                external=external,
                unproved_links=unproved_links + abstraction.unproved_links,
                checked=checked,
                policies=policies,
                inputs={
                    name: op.name
                    for op, (name, _) in placeholders.items()
                    if isinstance(op, ops.PhysicalTable)
                },
                doubles_before=any(map(_computes_doubles, before)),
                rounded_before=any(_computes_doubles(op, aggregates=False) for op in before),
                upstream=tuple(
                    up
                    for op in placeholders
                    if not isinstance(op, ops.PhysicalTable) and (up := _lookup(op)) is not None
                ),
            ),
        )
        return result, report


def _computes_doubles(query: Node, aggregates: bool = True) -> bool:
    """Whether `query` may compute a double, in place of only reading some;
    without `aggregates`, one other than an aggregate's value. True with a step
    in SQL (`sverify.sql`), which the expression holds as text."""
    from sverify.ibis_substrait.relations import SQLModel

    if query.find(SQLModel):
        return True
    known = (ops.Field, ops.Literal) if aggregates else (ops.Field, ops.Literal, ops.Reduction)
    values: Any = query.find(ops.Value)
    return any(v.dtype.is_floating() and not isinstance(v, known) for v in values)


def _with_upstream_choices(report: Report, result: ir.Table) -> Report:
    """`report`, proved over placeholders for its contracted inputs, with the
    choices those inputs leave open (#4474). A placeholder is one fixed
    table, so the body's proof says nothing of a `LIMIT` over ties upstream:
    the result is determined only where every contracted input is. An input
    read from a table (a stored node, a view) is data, whatever chose it."""
    root = result.op()
    open_ = [
        prov.report
        for op in root.find(lambda n: _lookup(n) is not None)
        if op is not root
        and not isinstance(op, ops.PhysicalTable)
        and (prov := _lookup(op)) is not None
        and not prov.report._exact
    ]
    if not open_:
        return report
    return replace(
        report,
        deterministic=report.deterministic and all(r.deterministic for r in open_),
        _exact=False,
        _class_places=[*report._class_places, *(p for r in open_ for p in r._class_places)],
        _tie_places=[*report._tie_places, *(p for r in open_ for p in r._tie_places)],
    )


def _context_of(body: ir.Table) -> Any:
    """The schema of the context `body` reads (D80), an SQL step's included,
    as an Arrow schema, or None: what `verify` records and a view binds."""
    found = _context.of_ibis(body, "portable")[1]
    return None if found is None else found.to_pyarrow()


def _marked_checked(report: Report) -> Report:
    """`report` (cached, so left as it is) with its unproved postconditions
    marked as checked on data."""
    ensures = [c if report._holds(c) else replace(c, checked=True) for c in report.ensures]
    return replace(report, ensures=ensures)


def _drop_as_select(node: Any, changed: Mapping[str, Any] | None) -> Any:
    """For `Node.replace`: a `drop` as the select of the columns that it keeps, which names
    them. `mentions` takes a `drop` to read every column."""
    node = node.__recreate__(changed) if changed else node
    if not isinstance(node, ops.DropColumns):
        return node
    parent: Any = node.parent
    kept: Any = node.schema
    return ops.Project(parent, {c: ops.Field(parent, c) for c in kept.names})


def _mentioning(
    body: ir.Table, requires: Mapping[str, Sequence[Condition]], ensures: Sequence[Condition]
) -> Callable[[str], bool]:
    """Whether a column's name is one that `body` or a condition mentions (`_mentioned_names`),
    where a `drop` mentions the columns that it keeps."""
    from sverify.ibis_substrait.prune import EVERYTHING

    op: Any = body.op()
    kept = op.replace(_drop_as_select).to_expr()
    names = {n.casefold() for n in _mentioned_names(kept, requires, ensures)}
    return lambda column: EVERYTHING in names or column.casefold() in names


def _callers(table: ir.Table) -> ir.Table | None:
    """`table` where it is on an Ibis backend of the caller's, not `sverify.connect()`'s."""
    return table if is_bound(table) and connection_of(table) is None else None


def _callers_tables(expr: ir.Table) -> list[ir.Table]:
    """The tables `expr` reads on an Ibis backend of the caller's, not `sverify.connect()`'s."""
    from sverify.ibis_substrait._base import leaves

    tables = [op.to_expr() for op in leaves(expr.op()).values()]
    tables = [t for t in tables if is_bound(t)]
    if all(connection_of(t) is None for t in tables):
        # Ibis runs an `ibis.memtable` on the backend of the tables beside it, or its default.
        held = expr.op().find(ops.InMemoryTable)
        tables += [op.to_expr() for op in held]  # type: ignore[attr-defined]
    return [t for t in tables if connection_of(t) is None]


def _check_options(
    on_unproved: Any, on_inferred: Any, on_violation: Any, check_requires: bool
) -> None:
    """Refuse a transform's options as `transform` and `ContractedTransform`
    alike take them (#4502 Z32)."""
    _checked_on_unproved(on_unproved)
    _checked_on_inferred(on_inferred)
    check_policy(on_violation)
    if not check_requires and on_violation not in (None, "error"):
        raise ValueError(
            f"on_violation={on_violation!r} acts on the checks of the preconditions on the "
            "data, which check_requires=False turns off"
        )


def transform(
    requires: Mapping[str, Sequence[Condition]] | Sequence[Condition] | None = None,
    ensures: Sequence[Condition] = (),
    *,
    on_unproved: OnUnproved = "error",
    check_requires: bool = True,
    check_engine: Engine | None = None,
    semantics: Semantics | None = None,
    on_inferred: OnInferred = "error",
    on_violation: Policy | None = None,
    schemas: Mapping[str, Any] | None = None,
) -> Callable[[Callable[..., ir.Table]], ContractedTransform]:
    """Decorate a function from Ibis tables to an Ibis table with a contract.

    `requires` maps parameter names to conditions on that input. On each call
    the postconditions are proved, the checker's answers cached by the
    request sent, and the call's own report is kept in `.report`; see the module docstring. With
    `on_unproved="check"`, unproved postconditions are checked on the output
    data instead: on inputs bound to a connection, when the transform is
    called; on a node, at every refresh, on the rows the batch inserts, before
    its sink commits. The report marks them `checked`. `check_engine` says
    where those checks on data run (see the module docstring).

    Piped from a source (`sverify.io`) or a node, `orders.pipe(doubled)`, or
    called on one, `doubled(orders)`, the transform builds a `sverify.Node`
    instead of an Ibis expression: transforms compose over sources,
    `.write(sink)` stores a result, and `refresh` keeps it up to date (see
    `sverify.Node`). `Node.pipe` also takes a plain function, which is a
    transform with no contract.

    Args:
        requires: Preconditions, as a mapping from parameter name to
            conditions on that input (or, for a function of one table, a
            list of its conditions): Ibis expressions (`_.amount >= 0`),
            functions of the table, SQL snippets (`"amount >= 0"`), `unique`
            or `references`. Default: none.
        ensures: Postconditions on the result, in the same forms (but not
            `references`). Default: none, which still rules out runtime
            errors.
        on_unproved: What happens when a postcondition, or a precondition on
            another contracted transformation's result, is not proved:
            `"error"` (the default) raises; `"check"` checks a postcondition
            on the output data instead (bound inputs, or a node at every
            refresh) and a precondition on a bound input's data; `"warn"`
            emits a warning and returns the result, and a node's refreshes
            run it unverified, each with an `UnverifiedRunWarning`
            (`refresh(unverified=True)`).
        check_requires: Whether to check preconditions on the data of bound
            inputs at call time, and that their dates, timestamps and
            `HUGEINT`s lie in the range the proof takes from the type.
            Default True. False with an
            `on_violation` other than `"error"` raises `ValueError`: that
            setting acts on those checks.
        check_engine: Where checks on data run, each condition's plan as
            Lean wrote it: `"duckdb"`, `"polars"` or `"spark"`, or None (the
            default) for the engine of the inputs' `sverify.connect()`
            connection. A table of another Ibis backend is checked by Ibis
            there. `refresh(engine=)` says where a node's plan runs.
        semantics: What the contract's SQL conditions mean in its proofs,
            as `verify`'s: `"portable"` or `"duckdb"`. Unstated (None), as
            `verify` infers it: the one semantics every `sv.sql` step of the
            body names, else `"portable"`.
        on_inferred: What a precondition sverify infers does, as
            `verify`'s. sverify infers the bounds it needs (`amount * 2` on
            BIGINT needs `_.amount < 2**62`). `"error"` (the default): the
            contract is not proved until `requires` states it or the
            transformation no longer needs it (`Report.needs`). `"warn"`:
            it is assumed and checked on the data or proved from table
            metadata, with an `sverify.errors.InferredWarning`. `"ignore"`:
            the same without the warning. `"off"`: nothing is inferred or
            assumed, so an integer `SUM` that may leave 64 bits is an error
            too, which the other values check on the data while the job
            runs (`Report.assumed`).
        on_violation: What a refresh does with a batch of a source that
            breaks one of these preconditions, inferred ones included:
            `"error"` raises `PreconditionError`; `"quarantine"`
            sets the offending rows aside with the reason, in the node's
            quarantine table, and the rest flows (of a key on two different
            rows, both go; rows identical in every column count once, so a
            redelivered duplicate is set aside and the kept row stays);
            `"hold"` commits nothing
            for the batch and holds the node at its versions until a later
            version of the source meets the preconditions. Default None:
            the source's `on_violation`, else `"error"`. Where two
            transforms state the same condition, the stricter holds.
        schemas: The schema of each input, by parameter name, as an
            `ibis.Schema` or a mapping from column name to type
            (`{"orders": {"id": "int64", "total": "int64"}}`). They let
            `sverify check file.py` prove the contract of a transform the
            file never applies, which is `fn.verify()`. Calls ignore them. Default: none.

    Returns:
        A decorator that turns the function into a `ContractedTransform`.

    Raises:
        TypeError: When decorating, if `requires` names a parameter the
            function does not have. Calls raise `PreconditionError`,
            `CompositionError`, `VerificationError` or `PostconditionError`
            from `sverify.errors` (see `ContractedTransform.__call__`).

    Examples:
        A contract that holds, on a source, and what the checker worked out about
        the output:

        ```python
        import pyarrow as pa
        import sverify as sv
        from ibis import _
        from sverify.io import StaticSource

        orders = StaticSource(
            pa.table({"id": [1, 2], "amount": [30, 5]}), name="orders"
        )

        @sv.transform(
            requires={"orders": [_.amount >= 0, _.id.notnull()]},
            ensures=[_.doubled >= 0, _.doubled.notnull(), "id IS NOT NULL"],
        )
        def doubled(orders):
            return orders.filter(orders.amount > 10).select(orders.id, doubled=orders.amount * 2)

        big = orders.pipe(doubled)  # a Node, proved here (as doubled(orders))
        doubled.report.verdict  # Verdict.PROVED
        str(doubled.report.facts["doubled"])  # 'an integer ≥ 22'
        big.refresh()
        big.to_arrow().to_pylist()  # [{'id': 1, 'doubled': 60}]
        ```

        Transforms compose: the downstream precondition is proved from the
        upstream guarantee, and a link that does not hold is refused:

        ```python
        from sverify.errors import CompositionError

        @sv.transform(requires={"t": [_.doubled >= 0]}, ensures=[_.plus >= 1])
        def plus_one(t):
            return t.select(t.id, plus=t.doubled + 1)

        big.pipe(plus_one)  # proved from what doubled guarantees

        @sv.transform(requires={"t": [_.doubled >= 100]})
        def huge(t):
            return t

        try:
            big.pipe(huge)
        except CompositionError as e:
            print(str(e).split(";")[0])
        # huge needs (_.doubled >= 100) (it may be FALSE on some rows) on 't'
        ```

        A postcondition that does not follow is refused:

        ```python
        from sverify.errors import VerificationError

        @sv.transform(requires={"orders": [_.amount >= 0]}, ensures=[_.total > 5])
        def total(orders):
            return orders.select(orders.id, total=orders.amount + 1)

        try:
            orders.pipe(total)
        except VerificationError as e:
            print(str(e).splitlines()[0])
        # could not prove: (_.total > 5) (it may be FALSE on some rows)
        ```
    """
    _check_options(on_unproved, on_inferred, on_violation, check_requires)
    return lambda fn: ContractedTransform(
        fn,
        requires=requires,
        ensures=ensures,
        on_unproved=on_unproved,
        check_requires=check_requires,
        check_engine=check_engine,
        semantics=semantics,
        on_inferred=on_inferred,
        on_violation=on_violation,
        schemas=schemas,
    )
