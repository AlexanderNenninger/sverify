"""Whether an engine's error is a run-time check of the plan firing (ruling 258).

A plan's run-time checks (the guards that raise, `Dialect.raise_`, Polars's
`RuntimeIssue`, and sverify's own `CheckFired`) stop a run on data that breaks
a condition the proof assumed, before anything is committed. A refresh holds
such a node; any other error stays an error. This is the one place that tells
the two apart, by asking each installed engine (`ProfilePlugin.fired_check`,
ruling 408).
"""

from __future__ import annotations

from sverify._unsupported import CheckFired, SverifyError
from sverify.profiles import plugins


def fired_check(error: BaseException) -> str | None:
    """What a run-time check that fired says, without the data it fired on,
    or None where `error` is not one (a crash, I/O, a sverify error).

    The error, or the error it was raised from, is sverify's own check
    (`CheckFired`), or else asked of every installed engine's
    `ProfilePlugin.fired_check`.
    """
    checks = [p.fired_check for p in plugins().values() if p.fired_check is not None]
    for e in (error, error.__cause__):
        if e is None or isinstance(e, SverifyError):
            continue
        if isinstance(e, CheckFired):
            return e.check
        for check in checks:
            if (message := check(e)) is not None:
                return message
    return None
