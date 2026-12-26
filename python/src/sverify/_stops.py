"""The checks a run may stop on at a limit of its engine, where the portable semantics has a value
(ruling 578, #6141): one table that the writers' errors and the routes' lines both read.

The checker lists which of them a plan's run writes and may meet (`Epsilon.engineStops`, its
`unchecked_on`). This table says what each checks. An issue of the portable semantics (a division
by zero, a `SUM` that leaves its type) is not here: a report names it (`Report.issues`,
`Report.assumed`).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

INFINITE = "overflow to infinity"


@dataclass(frozen=True)
class Stop:
    """A check at an engine's limit."""

    condition: str
    """What the run needs of the data, in words, without a colon: an engine's error is read up to
    its first one (`sverify._fired`)."""
    engines: frozenset[str] | None = None
    """The engines whose run writes it, or None for every one."""


_RESULT = Stop("the engine's own result stays within the largest double")
_SUM = Stop("the sum of a group stays within the largest double")
_CORR = Stop(
    "each spread and their product lie in the range the engine's arithmetic holds "
    "(about 3e-145 to 8e140)"
)

#: Each check by its kind and operation, as the checker names them.
STOPS: Mapping[tuple[str, str], Stop] = {
    **{(INFINITE, op): _RESULT for op in ("add", "subtract", "multiply", "divide", "power", "exp")},
    (INFINITE, "avg"): _SUM,
    (INFINITE, "sum"): _SUM,
    (INFINITE, "corr"): _CORR,
    ("subnormal divisor", "divide"): Stop("the divisor is not subnormal", frozenset({"polars"})),
    ("quantile count beyond 10^14", "quantile_cont"): Stop(
        "a group has at most 10^14 values", frozenset({"duckdb"})
    ),
    # Not a check of sverify's: the engine's own error.
    ("SUM overflow", "decimal sum"): Stop("every partial sum of a group stays within 128 bits"),
}


def route_line(kind: str, operation: str) -> str:
    """How a route lists the check: "overflow to infinity (avg): the sum of a group …"."""
    return f"{kind} ({operation}): {STOPS[kind, operation].condition}"


def message(kind: str, operation: str) -> str:
    """What a run says that stops on the check: its kind, then what the data broke."""
    return f"{kind}: {STOPS[kind, operation].condition}"


def applies(kind: str, operation: str, engine: str) -> bool:
    """Whether `engine`'s run writes the check."""
    engines = STOPS[kind, operation].engines
    return engines is None or engine in engines
