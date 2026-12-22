"""A raise of the written plan that a reported assumption explains (#2162,
rulings 230 and 233).

Maintainer tooling (`sverify_dev`): not in the wheel.

A written plan raises an `sverify:`-tagged error where an assumed issue it
checks at run time occurs (a `SUM` leaving 64 bits, a cast to 32 bits that
does not fit, an integer operation that wraps). That is the check doing its
job, not a disagreement, when the report lists the issue (`Report.assumed`)
and the Lean checker finds the same issue on the same data
(`lean_may_raise`, `--may-raise`, or the reference's raise, `--raises`).
An engine's typed raise (`RuntimeIssue`) stands for the tag of the kind of
issue it names (`tag_of`). The replay (`slt`) and the fuzz (`fuzz`) call
`checked` for one class of this shape; a raise the report does not list, or
the checker does not find, stays a disagreement, and is a soundness-relevant
gap to report (ruling 230, C2).
"""

from __future__ import annotations

#: What the written plan's tagged errors say, the kinds of `Issue` the report
#: lists for the assumption behind them, and the `Issue` constructors the
#: Lean checker reports for it.
TAGS: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("integer overflow in SUM", ("SUM overflow",), ("sumWraps", "SUM overflow")),
    ("list_sum out of range", ("domain error",), ("domain",)),
    ("CAST to", ("overflow", "cast out of range"), ("wraps", "badCast")),
    # Before "overflow", which it starts with.
    ("overflow to infinity", ("overflow to infinity",), ("infinite", "overflow to infinity")),
    ("overflow", ("overflow",), ("overflow", "wraps")),
)


def _kinds(text: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    return next(((ks, ls) for tag, ks, ls in TAGS if text.startswith(tag)), ((), ()))


def tag_of(kind: str) -> str | None:
    """The tag of a raise of the report's `kind` (an engine's typed raise,
    `RuntimeIssue.issue`): the one of that kind alone, else the first that
    lists it; None for a kind no tag stands for (#4147)."""
    tags = [(tag, ks) for tag, ks, _ in TAGS if kind in ks]
    return next((tag for tag, ks in tags if ks == (kind,)), tags[0][0] if tags else None)


def _named(kinds: tuple[str, ...], listed: list[str]) -> list[str]:
    return sorted({a for a in listed if a.split(":", 1)[0] in kinds})


#: Why a tagged raise stays a disagreement when the report lists several issues of its kind.
AMBIGUOUS = (
    "several issues of the raise's kind, and the harness cannot tell which raised (ruling 236, C1)"
)


def ambiguous(message: str, listed: list[str]) -> str | None:
    """`AMBIGUOUS` if the engine's `message` is a tagged raise whose kind
    the report lists more than once, so `checked` leaves it a disagreement; None otherwise."""
    if "sverify:" not in message:
        return None
    kinds, _ = _kinds(message.split("sverify:", 1)[1].strip())
    return AMBIGUOUS if len(_named(kinds, listed)) > 1 else None


def lean_raises(plan_with_data: str) -> str:
    """The issue the reference raises on the plan (`--raises`); empty for none."""
    from sverify.engine import run_checker

    code, out, _ = run_checker(("--raises",), plan_with_data)
    return out.strip() if code == 0 else ""


def checked(message: str, listed: list[str], plan_with_data: str) -> str | None:
    """`checked: <issue>` if the engine's `message` is a tagged raise of an
    issue `listed` (the `str` of each of the report's errors and assumptions,
    `kind: expression`) holds and the checker finds on `plan_with_data` (the
    written plan with the tables inlined); None otherwise."""
    from sverify._lean_eval import lean_may_raise

    if "sverify:" not in message:
        return None
    text = message.split("sverify:", 1)[1].strip()
    kinds, lean = _kinds(text)
    # The message names the operation by its tag only, so the raise is tied to
    # the report's issue of that kind when exactly one is listed (ruling 236,
    # C1); with several, the harness cannot tell which one raised.
    named = _named(kinds, listed)
    if len(named) != 1:
        return None

    # The same kind of issue in the checker, on the same data (ruling 230, C1):
    # an assumption an engine may raise (`--may-raise`, which reports every one
    # `--assumed` does, and an overflow of some order of an aggregate's finite
    # doubles, ruling 417), or one the reference raises (`--raises`), asked
    # only where the first finds none.
    for ask in (lean_may_raise, lean_raises):
        if (found := ask(plan_with_data)) and found.rsplit(".", 1)[-1] in lean:
            return f"checked: {named[0]} (Lean: {found})"
    return None
