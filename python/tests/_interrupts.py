"""Ctrl-C at each place of a call where Python can raise it, one after the other."""

from __future__ import annotations

import sys
import threading
from collections.abc import Callable
from types import CodeType
from typing import Any


def _in_python(called: Any) -> bool:
    return hasattr(getattr(called, "__func__", called), "__code__")


def interrupted(nth: int, call: Callable[[], Any], wanted: Callable[[CodeType], bool]) -> bool:
    """`call`, stopped on this thread at the `nth` place in the functions that
    `wanted` accepts, or in the Python functions they call; False where they have
    fewer. Not in one that C code calls back: DuckDB raises an error of its own there.
    Python drops what is raised in a weakref's callback or a `__del__`, which run wherever
    an object is freed, also one of another test: the next place gets the interrupt then
    (#6992). One that `call` itself swallows still gives False.

    The places are the starts and ends of functions and the ends of C calls. A
    signal arrives at those too, and where a loop goes back, which isn't a place
    here: a function whose loop calls nothing needs `sys.monitoring`'s `JUMP`.
    A trace of each step (`f_trace_opcodes`) would stop there as well, and in a
    CI shard under coverage it crashes CPython 3.12.16: `sys_trace_instruction_func`
    calls a trace function that is gone (#6177)."""
    monitoring = sys.monitoring
    tool, on, me = monitoring.DEBUGGER_ID, monitoring.events, threading.get_ident()
    in_c: dict[Any, bool] = {}  # by frame: whether it waits for a call of C code
    places = 0
    report = sys.unraisablehook

    def dropped(error: Any) -> None:
        nonlocal nth
        if isinstance(error.exc_value, KeyboardInterrupt) and places >= nth:
            nth = places + 1
        else:
            report(error)

    def at(event: int) -> Callable[..., None]:
        def place(code: CodeType, _: int = 0, called: Any = None, *__: object) -> None:
            nonlocal places
            if threading.get_ident() != me or code is dropped.__code__:
                return
            frame = sys._getframe(1)
            caller = frame.f_back
            if ours := wanted(code):
                in_c[frame] = event == on.CALL and not _in_python(called)
            elif caller is None or not wanted(caller.f_code) or in_c.get(caller):
                return
            if event in (on.C_RETURN, on.C_RAISE) and not ours:
                return
            if event != on.CALL:
                places += 1
                if places == nth:
                    raise KeyboardInterrupt

        return place

    events = (on.PY_START, on.PY_RESUME, on.PY_RETURN, on.PY_YIELD, on.CALL)
    monitoring.use_tool_id(tool, "interrupted")
    sys.unraisablehook = dropped
    try:
        for event in (*events, on.C_RETURN, on.C_RAISE):
            monitoring.register_callback(tool, event, at(event))
        monitoring.set_events(tool, sum(events))
        call()
    except KeyboardInterrupt:
        return True
    finally:
        monitoring.set_events(tool, 0)
        sys.unraisablehook = report
        for event in (*events, on.C_RETURN, on.C_RAISE):
            monitoring.register_callback(tool, event, None)
        monitoring.free_tool_id(tool)
        in_c.clear()
    return False
