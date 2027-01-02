"""Which engines run each function, as the checker states it
(`_checker.EngineEntry`), and over which window frames their plugins refuse it
(`EnginePlugin.refuses`; #271, #1189), checked in one walk over the functions a
plan calls, before `to_sql` and `run_plan` dispatch.

Internal: not part of sverify's public API. Refusals that depend on more
than the function's name stay with the engine: an `avg` with an integer
result, a `substring` whose start may be negative, `round(x, d)`, `TRY_CAST`,
times of day, lists.
"""

from __future__ import annotations

import contextlib
from typing import Any, Literal

from sverify import _checker, _plan_read, black_box
from sverify._unsupported import (  # noqa: F401  (re-exported)
    MIN_MOD_GUARD,
    OPEN_COVERAGE,
    RANGE_GUARD,
    EngineMissingError,
    FrameKind,
    PluginConflictError,
    UnsupportedError,
    not_yet,
)


def _engines() -> dict[str, Any]:
    """The installed engines' plugins: those that run plans or write their
    SQL (a profile alone is no engine)."""
    from sverify import _plugins

    return {e: p for e, p in _plugins.plugins().items() if p.runner or p.dialect}


#: The standard functions that some engines run and others don't (ruling 409
#: R1): each runs only on an engine that lists it (`EngineEntry.functions`).
#: An engine's list grants a name to its own engine and takes none from another.
EXTRAS = frozenset(
    {
        *("first", "last", "arg_min", "arg_max", "mode", "string_agg", "array_agg"),
        *("median", "quantile_cont", "quantile_disc", "covar_samp", "covar_pop", "corr"),
        *("regexp_extract", "regexp_replace", "md5", "sha256", "sverify_pair", "sverify_raise"),
        "sverify_decimal_avg",
        *("list_prepend", "list_concat", "list_contains", "list_position", "flatten"),
    }
)

#: The functions some engines run over a window and others don't: each runs
#: over one only on an engine that lists it (`EngineEntry.window_functions`).
WINDOW_EXTRAS = frozenset({"variance", "std_dev", "first", "last", "string_agg"})


def _frame(call: dict) -> tuple[tuple[FrameKind, ...], str]:
    """The kinds of the frame of the window function `call`, and the frame as SQL writes it,
    an offset over a timestamp in microseconds, as the plan states it."""
    offset = False

    def bound(name: str, side: str) -> str:
        nonlocal offset
        b = call.get(name) or {}
        if "currentRow" in b:
            return "CURRENT ROW"
        for way in ("preceding", "following"):
            if way in b:
                # Protobuf JSON leaves out an offset of 0.
                n = int((b[way] or {}).get("offset", 0))
                offset = offset or n != 0
                return f"{n} {way.upper()}" if n else "CURRENT ROW"
        return f"UNBOUNDED {side}"

    lo, hi = bound("lowerBound", "PRECEDING"), bound("upperBound", "FOLLOWING")
    unit: Literal["ROWS", "RANGE"] = (
        "ROWS" if call.get("boundsType") == "BOUNDS_TYPE_ROWS" else "RANGE"
    )
    text = f"{unit} BETWEEN {lo} AND {hi}"
    if not offset:
        return (unit,), text
    return (unit, "ROWS offset" if unit == "ROWS" else "RANGE offset"), text


def _frame_reason(name: str, kinds: tuple[FrameKind, ...], engine: str) -> tuple[str, str] | None:
    """Why `engine` refuses the function `name` over a frame of `kinds`, and what tracks it, as
    its plugin says (`EnginePlugin.refuses`), or None."""
    p = _engines().get(engine.lower())
    if p is None:
        return None
    return next((p.refuses[name, k] for k in kinds if (name, k) in p.refuses), None)


def _refused_frame(
    name: str, call: dict, engine: str, err: type[Exception], for_good: bool
) -> Exception | None:
    """The refusal of the window function `name` over the frame of its `call`, None where
    `engine` runs it, or refuses it for good and the caller asks for that later (`check`)."""
    p = _engines().get(engine.lower())
    if p is None or all(k[0] != name for k in p.refuses):
        return None
    kinds, frame = _frame(call)
    given = _frame_reason(name, kinds, engine)
    if given is None or not (given[1] or for_good):
        return None
    why, issue = given
    why = f"{_LABELS.get(name, name)} over the frame {frame} on {engine}: {why}"
    if not issue:
        hint = _REWRITE
    else:
        runs = sorted(
            e
            for e in _readable()
            if window_supported(name, e) and _frame_reason(name, kinds, e) is None
        )
        hint = (f"run it with engine={runs[0]!r}" if runs else _REWRITE) + f" ({issue})"
    error = err(f"{why}; {hint}")
    if isinstance(error, UnsupportedError):
        error.why, error.hint = why, hint
    return error


def _readable() -> list[str]:
    """The installed engines a hint may name: those the checker in use states
    the functions of (`_checker.engine_entry`). Only the engine a call names raises."""
    out = []
    for e, p in _engines().items():
        with contextlib.suppress(EngineMissingError, PluginConflictError):
            _checker.engine_entry(p)
            out.append(e)
    return out


def _runs(name: str, engine: str, field: Literal["functions", "window_functions"]) -> bool:
    p = _engines().get(engine.lower())
    if p is None:
        return True
    entry = _checker.engine_entry(p)
    if name in entry.refused:
        return False
    if name in getattr(entry, field):
        return True
    if field == "window_functions":
        return name not in WINDOW_EXTRAS
    return name in black_box.standard_names() and name not in EXTRAS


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
    (`EngineEntry.guards`) or runs every guard (`sverify_raise` as a
    function). What other engines list changes nothing for it."""
    p = _engines().get(engine.lower())
    return p is not None and (_lists(p, msg) or ok("sverify_raise", engine))


def _lists(plugin: Any, msg: str | None) -> bool:
    """Whether `plugin` lists the guard with message `msg`."""
    return msg is not None and msg.startswith(_checker.engine_entry(plugin).guards)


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


#: What to do about a function refused for good, which no issue tracks.
_REWRITE = "rewrite this step"
_ISSUES = "https://github.com/AlexanderNenninger/sverify/issues"
_FACTS = "https://github.com/AlexanderNenninger/sverify/blob/main/engines/{}/facts"


def reason(name: str, engine: str) -> tuple[str, str] | None:
    """Why `engine` refuses the function `name` and what tracks it, as the checker
    states it (`EngineEntry.refused`), for an engine from outside out of its manifest;
    else None. A refusal that nothing tracks is for good, which sverify says of its own
    engines. For another it says whose word it is (ruling 688, F-5)."""
    from sverify import _plugins

    p = _engines().get(engine.lower())
    stated = None if p is None else _checker.engine_entry(p).refused.get(name)
    if p is None or stated is None:
        return None
    why, tracker = stated.reason, _tracker(stated, p.engine)
    if not tracker and p.engine not in _plugins._engine_extras():  # noqa: SLF001
        why = f"{p.engine}'s package refuses {name}: {why}"
    return why, tracker


def _tracker(stated: _checker.RefusedFunction, engine: str) -> str:
    """Where to read on about a function that `engine` refuses: the issue that tracks it, or
    else the facts that show it; empty for one refused for good."""
    from sverify import _plugins

    if stated.issue is not None:
        return f"see #{stated.issue}, {_ISSUES}/{stated.issue}"
    if not stated.ids:
        return ""
    if engine in _plugins._engine_extras():  # noqa: SLF001
        return "see " + ", ".join(f"{_FACTS.format(engine)}/{i}.json" for i in stated.ids)
    return f"see {', '.join(stated.ids)} in {_plugins.facts_of(engine)}"


def supported(name: str, engine: str) -> bool:
    """Does `engine` run the function `name` (a plan name, its signature
    aside)? The checker's list of its functions says so."""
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
    given = reason(name, engine)
    if given is not None and not given[1]:
        return f"{given[0]}; {_REWRITE}"
    over = window and name in WINDOW_EXTRAS and supported(name, engine)
    label = _LABELS.get(f"{name} OVER" if over else name, name)
    field = "window_functions" if over else "functions"
    runs = sorted(e for e in _readable() if _runs(name, e, field))
    if not runs:
        # No installed engine runs it. DuckDB is a base dependency, so it refuses too.
        why = f"{given[0]}; " if given else ""
        issue = given[1] if given else not_yet(engine)
        return f"{label}: {why}no installed engine runs it; rewrite the step ({issue})"
    exit_ = f"run it with engine={runs[0]!r}"
    if given:
        why, issue = given
        return f"{label}: {why}; {exit_} ({issue})"
    where = _listed(runs)
    return (
        f"{label} runs on {where} only: {exit_} ({engine} does not run it yet; {not_yet(engine)})"
    )


def refused(
    name: str, engine: str, err: type[Exception] = ValueError, window: bool = False
) -> Exception:
    """`refusal` as an `err`, whose `why` and `hint` are apart (#4945) where
    the engine refuses the function for good."""
    error, given = err(refusal(name, engine, window)), reason(name, engine)
    if isinstance(error, UnsupportedError) and given is not None and not given[1]:
        error.why, error.hint = given[0], _REWRITE
    return error


#: The nodes that call a function by its anchor.
_CALLS = ("scalarFunction", "measure", "windowFunction")


def check(
    plan: Any, engine: str, err: type[Exception] = ValueError, *, for_good: bool = True
) -> None:
    """Raise `err` for the first function the plan calls that `engine` does
    not run, in the plan's order (a node before its arguments). `for_good=False`
    passes over those it refuses for good (`reason` without what tracks it), for a
    caller that asks for them later."""
    fns = _plan_read.function_names(plan, err)
    # The functions found to run, so each is asked about once.
    runs: set[tuple[str, bool]] = set()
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
                    if engine.lower() in _engines() and _guard_runs(msg, engine, ok):
                        continue
                    readable = _readable()
                    if any(_lists(_engines()[e], msg) for e in readable):
                        able = [e for e in readable if _guard_runs(msg, e, ok)]
                        raise err(
                            f"{_guard_text(msg)} runs on {_listed(sorted(able))} only: "
                            f"{engine} has no way to raise its guard ({not_yet(engine)})"
                        )
                    # A guard no engine lists is a function like any other.
                if base is None:
                    continue
                if (base, window) not in runs:
                    given = reason(base, engine)
                    if not for_good and given is not None and not given[1]:
                        continue
                    if not ok(base, engine):
                        raise refused(base, engine, err, window)
                    runs.add((base, window))
                if window:
                    error = _refused_frame(base, call, engine, err, for_good)
                    if error is not None:
                        raise error


#: The range a `CORR`'s spreads (`MAX - MIN` of each side, and their product) must lie in
#: for an engine's value to be the correlation (ruling 520, #5191): their squares'
#: sums then stay normal doubles for up to 2**32 pairs (`S_xx` in `[s_x^2 / 2, n s_x^2]`,
#: so `S_xx * S_yy` in `[2^-962, 2^1000]`). Outside it the written query raises.
CORR_SPREAD_MIN = 2.0**-480
CORR_SPREAD_MAX = 2.0**468
