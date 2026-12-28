"""The checks a run may stop on at a limit of its engine, where the portable semantics has a value
(ruling 578, #6141): one table that the writers' errors and the routes' lines both read.

The checker lists which of them a plan's run writes and may meet (`Epsilon.engineStops`, its
`unchecked_on`). This table says what each checks. An issue of the portable semantics (a division
by zero, a `SUM` that leaves its type) is not here: a report names it (`Report.issues`,
`Report.assumed`). An engine package reads the errors' words as
`sverify.engines.plan.stop_message`.
"""

from __future__ import annotations

from collections.abc import Mapping

INFINITE = "overflow to infinity"
NAN = "variance computed as NaN"
#: `Decimal128.wideProduct`, on an engine whose exactness kind divides a decimal `AVG` first.
WIDE_PRODUCT = "decimal product past 126 bits"
POSITION = "list position beyond 2^31 - 1"

_RESULT = "the engine's own result stays within the largest double"
_SUM = "every partial sum of a group stays within the largest double"
_VARIANCE = "the sum of a group's squared deviations stays within the largest double"
_COVARIANCE = (
    "every partial sum of the products of a group's deviations stays within the largest double"
)
_CORR = (
    "each spread and their product lie in the range the engine's arithmetic holds "
    "(about 3e-145 to 8e140)"
)

#: The operations on doubles that check their own result. A run under an engine's own semantics
#: lets their infinity through (`finite="aggregates"`), and keeps every other check.
OPERATIONS = ("add", "subtract", "multiply", "divide", "power", "exp")

#: What the run needs of the data, by the check's kind and operation, as the checker names them.
#: Without a colon: an engine's error is read up to its first one (`sverify._fired`).
STOPS: Mapping[tuple[str, str], str] = {
    **{(INFINITE, op): _RESULT for op in OPERATIONS},
    (INFINITE, "avg"): _SUM,
    (INFINITE, "sum"): _SUM,
    (INFINITE, "variance"): _VARIANCE,
    (INFINITE, "covariance"): _COVARIANCE,
    (INFINITE, "corr"): _CORR,
    (NAN, "variance"): _VARIANCE,
    (NAN, "covariance"): _COVARIANCE,
    ("subnormal divisor", "divide"): "the divisor is not subnormal",
    ("quantile count beyond 10^14", "quantile_cont"): "a group has at most 10^14 values",
    (WIDE_PRODUCT, "multiply"): (
        "the product, in units of its last place, is at most 2^126 - 1 (about 8.5e37)"
    ),
    (WIDE_PRODUCT, "avg"): "the average is at most about 8.5e33 units of its values' last place",
    **{
        (POSITION, op): "of the lists it searches or orders, none has more than 2147483647 elements"
        for op in ("list_position", "list order")
    },
    # Not a check of sverify's: the engine's own error.
    ("SUM overflow", "decimal sum"): "every partial sum of a group stays within 128 bits",
}


def route_line(kind: str, operation: str) -> str:
    """How a route lists the check: "overflow to infinity (avg): every partial sum of …"."""
    return f"{kind} ({operation}): {STOPS[kind, operation]}"


def stop_message(kind: str, operation: str) -> str:
    """What a run says that stops on the check `kind` of `operation`, at a limit of its engine: the
    kind, then what the run needs of the data. An error's kind is read up to the first colon."""
    return f"{kind}: the run needs that {STOPS[kind, operation]}"
