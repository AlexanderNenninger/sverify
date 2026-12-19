"""Which engines run each function, as their plugins say
(`ProfilePlugin.functions`, `window_functions`, `refuses`, `guards`; #271,
#1189), checked in one walk over the functions a plan calls, before `to_sql`
and `run_plan` dispatch.

Internal: not part of sverify's public API. Refusals that depend on more
than the function's name stay with the engine: an `avg` with an integer
result, a `substring` whose start may be negative, `round(x, d)`, `TRY_CAST`,
times of day, lists.
"""

from __future__ import annotations

import functools
import json
from importlib import resources
from typing import Any

from sverify import _lean_tables, _plan_read, black_box
from sverify._unsupported import (  # noqa: F401  (re-exported)
    DUCKDB_ONLY,
    MIN_MOD_GUARD,
    OPEN_COVERAGE,
    RANGE_GUARD,
    not_yet,
)


def _engines() -> dict[str, Any]:
    """The installed engines' plugins: those that run plans or write their
    SQL (a profile alone is no engine)."""
    from sverify import profiles

    return {e: p for e, p in profiles.plugins().items() if p.runtime or p.dialect}


#: The guards the checker's parser reads beside the model's functions: `AND` and
#: `OR` that run each operand only where the earlier ones leave the result open
#: (`Expr.andG`, `Guard.lean`; `plan_json.logical` writes them).
_GUARDS = frozenset({"sverify_and", "sverify_or"})


@functools.cache
def standard_names() -> frozenset[str]:
    """The standard functions (ruling 409 R1-4): the model's (`Functions.lean`,
    through the snapshot, and its guards), and Substrait's extensions'
    (`_substrait_extensions.json`), less the black boxes. Each runs on every
    engine unless it is an extra or its engine refuses it; any other name runs
    only where an engine lists it."""
    text = resources.files("sverify").joinpath("_substrait_extensions.json").read_text("utf-8")
    model = {r["name"] for r in _lean_tables.export("functions")} | _GUARDS
    names = model | set(json.loads(text)["functions"])
    return frozenset(names - black_box.NAMES)


#: The standard functions that some engines run and others don't (ruling 409
#: R1): each runs only on an engine that lists it (`ProfilePlugin.functions`).
#: A plugin's list grants a name to its own engine and takes none from another.
EXTRAS = frozenset(
    {
        *("first", "last", "arg_min", "arg_max", "mode", "string_agg", "array_agg"),
        *("median", "quantile_cont", "quantile_disc", "covar_samp", "covar_pop", "corr"),
        *("regexp_extract", "regexp_replace", "md5", "sha256", "sverify_pair", "sverify_raise"),
        *("list_prepend", "list_concat", "list_contains", "list_position", "flatten"),
    }
)

#: The functions some engines run over a window and others don't: each runs
#: over one only on an engine that lists it (`ProfilePlugin.window_functions`).
WINDOW_EXTRAS = frozenset({"variance", "std_dev", "first", "last", "string_agg"})


def _runs(name: str, engine: str, field: str) -> bool:
    p = _engines().get(engine.lower())
    if p is None:
        return True
    if name in p.refuses:
        return False
    if name in getattr(p, field):
        return True
    if field == "window_functions":
        return name not in WINDOW_EXTRAS
    return name in standard_names() and name not in EXTRAS


def _guard_message(call: dict) -> str | None:
    """The message of the guard `call` (`sverify_raise`), None where it has
    no literal one."""
    for arg in call.get("arguments", [])[1:]:
        msg = (arg.get("value") or {}).get("literal", {}).get("string")
        if isinstance(msg, str):
            return msg
    return None


def _guard_runs(msg: str | None, engine: str, ok: Any) -> bool:
    """Whether `engine` runs the guard with message `msg`: it lists the guard
    (`ProfilePlugin.guards`) or runs every guard (`sverify_raise` as a
    function). What other engines list changes nothing for it."""
    p = _engines().get(engine.lower())
    return p is not None and (_lists(p, msg) or ok("sverify_raise", engine))


def _lists(plugin: Any, msg: str | None) -> bool:
    """Whether `plugin` lists the guard with message `msg`."""
    return msg is not None and msg.startswith(plugin.guards)


def _guard_text(msg: str | None) -> str:
    """What a refusal calls the guard with message `msg`: the integer `%` under
    `semantics="duckdb"` (`MIN_MOD_GUARD`), a RANGE frame, or another guard
    by its message."""
    if msg is not None and msg.startswith(MIN_MOD_GUARD):
        return 'an integer % under semantics="duckdb" (it raises at MIN % -1)'
    if msg is not None and msg.startswith(RANGE_GUARD):
        return "a RANGE frame with offsets over an integer"
    return f"the guard {msg!r}" if msg is not None else _LABELS["sverify_raise"]


#: What a refusal calls a function: the Ibis and SQL names users write,
#: where the plan's name differs (#655).
_LABELS = {
    "sverify_pair": "covariance and correlation (Ibis cov, corr)",
    "quantile_cont": "median() or quantile() (SQL median, quantile_cont)",
    "quantile_disc": "quantile() (SQL quantile_disc)",
    "sverify_raise": (
        "a guard that raises (a date from columns, Ibis ibis.date, SQL make_date; "
        "a RANGE frame with offsets over an integer)"
    ),
    "regexp_extract": "re_extract() (SQL regexp_extract)",
    "regexp_replace": "re_replace() (SQL regexp_replace)",
    "first": "first() (SQL first)",
    "last": "last() (SQL last)",
    "mode": "mode() (SQL mode)",
    "median": "median() (SQL median)",
    "string_agg": "group_concat() (SQL string_agg)",
    "array_agg": "collect() (SQL array_agg, list)",
    "arg_min": "argmin() (SQL arg_min)",
    "arg_max": "argmax() (SQL arg_max)",
    "covar_samp": "cov() (SQL covar_samp)",
    "covar_pop": "cov(how='pop') (SQL covar_pop)",
    "md5": "hexdigest('md5') (SQL md5)",
    "variance OVER": "var() over a window (SQL var_samp, var_pop OVER)",
    "std_dev OVER": "std() over a window (SQL stddev_samp, stddev_pop OVER)",
    "string_agg OVER": "group_concat() over a window (SQL string_agg OVER)",
    "first OVER": "first() over a window (SQL first_value OVER)",
    "last OVER": "last() over a window (SQL last_value OVER)",
    "sha256": "hexdigest('sha256') (SQL sha256)",
    "list_prepend": "a list of computed values (SQL [a, b], list_prepend)",
    "flatten": "flatten() (SQL flatten, and list() keeping NULLs)",
}


class _NoPlugin:
    refuses: dict[str, tuple[str, str]] = {}


_NO_PLUGIN = _NoPlugin()


def supported(name: str, engine: str) -> bool:
    """Does `engine` run the function `name` (a plan name, its signature
    aside)? Its plugin says so (`ProfilePlugin.functions`, `refuses`)."""
    return _runs(_plan_read.base_name(name), engine, "functions")


def window_supported(name: str, engine: str) -> bool:
    """Does `engine` run the function `name` over a window?"""
    base = _plan_read.base_name(name)
    return supported(name, engine) and _runs(base, engine, "window_functions")


def _listed(names: list[str]) -> str:
    """`a`, `a and b`, `a, b and c`."""
    return " and ".join(filter(None, (", ".join(names[:-1]), names[-1])))


def refusal(name: str, engine: str, window: bool = False) -> str:
    """Why `engine` refuses the function `name` (over a window, `window`)."""
    if name in black_box.NAMES:
        return black_box.refusal(name, engine)
    over = window and name in WINDOW_EXTRAS and supported(name, engine)
    label = _LABELS.get(f"{name} OVER" if over else name, name)
    field = "window_functions" if over else "functions"
    runs = sorted(e for e in _engines() if _runs(name, e, field))
    reason = (_engines().get(engine.lower()) or _NO_PLUGIN).refuses.get(name)
    if not runs:
        # No installed engine runs it. DuckDB is a base dependency, so it refuses too.
        why = f"{reason[0]}; " if reason else ""
        issue = reason[1] if reason else not_yet(engine)
        return f"{label}: {why}no installed engine runs it; rewrite the step ({issue})"
    exit_ = f"run it with engine={runs[0]!r}"
    if reason:
        why, issue = reason
        return f"{label}: {why}; {exit_} ({issue})"
    where = _listed(runs)
    return (
        f"{label} runs on {where} only: {exit_} ({engine} does not run it yet; {not_yet(engine)})"
    )


#: The nodes that call a function by its anchor.
_CALLS = ("scalarFunction", "measure", "windowFunction")


def check(plan: Any, engine: str, err: type[Exception] = ValueError) -> None:
    """Raise `err` for the first function the plan calls that `engine` does
    not run, in the plan's order (a node before its arguments)."""
    fns = _plan_read.function_names(plan, err)

    rels = plan.get("relations", []) if isinstance(plan, dict) else plan
    for node in _plan_read.objects(rels, ordered=True):
        for key in _CALLS:
            call = node.get(key)
            if isinstance(call, dict):
                # Protobuf JSON leaves out anchor 0.
                name = fns.get(call.get("functionReference", 0))
                window = key == "windowFunction"
                ok = window_supported if window else supported
                base = _plan_read.base_name(name) if name is not None else None
                if base == "sverify_raise":
                    msg = _guard_message(call)
                    listed = [e for e, p in _engines().items() if _lists(p, msg)]
                    if engine.lower() in _engines():
                        runs = _guard_runs(msg, engine, ok)
                    else:  # an engine not installed: any guard no engine lists
                        runs = not listed
                    if runs:
                        continue
                    if not listed:
                        raise err(refusal(base, engine, window))
                    able = [e for e in _engines() if _guard_runs(msg, e, ok)]
                    raise err(
                        f"{_guard_text(msg)} runs on {_listed(sorted(able))} only: "
                        f"{engine} has no way to raise its guard ({not_yet(engine)})"
                    )
                if name is not None and not ok(name, engine):
                    raise err(refusal(_plan_read.base_name(name), engine, window))
