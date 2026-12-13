"""A proposal and its confirmation, the record `sverify.proposers` makes
and `Report.rewrites.proposals` keeps (#2245). Here, below the report, so the
report reads its record back without importing the proposers; documented as
`sverify.proposers.Confirmation` and `sverify.proposers.Proposal`."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

Code = Literal["confirmed", "refuted", "unconfirmed", "refused"]
"""A proposal's verdict: confirmed (by `Confirmation.proved_by`), refuted (shown
wrong, by a counterexample), unconfirmed (neither), or refused (the
confirmer would not take it, `Confirmation.reason` says why)."""


@dataclass(frozen=True)
class Confirmation:
    """Whether a proposal is confirmed, and by what, or why not.

    For a rewrite, `confirmed` is a refinement of the rows only: running the
    confirmed plan still needs the checker's run gate, which decides where it
    may raise."""

    code: Code
    proved_by: tuple[str, ...] = ()
    """What confirmed it: `"Rel.eval"` for a counterexample evaluated on the
    plan, `"replay"` for a rewrite script the checker replayed."""
    reason: str | None = None
    """Why it is not confirmed, in words."""
    bound: int | None = None
    """For `unconfirmed`: the size up to which the search found no difference,
    when there was one."""

    @property
    def ok(self) -> bool:
        """Is it confirmed?"""
        return self.code == "confirmed"


@dataclass(frozen=True)
class Proposal:
    """What a proposer proposes for one obligation."""

    proposer: str
    value: Any
    """By kind: the conditions per table (`Inferred`), a `Counterexample`, or
    a `Script`. None in a proposal read back from a report's JSON."""
    verdict: Confirmation | None = None
    """None until something confirms or refuses it."""
    result: Any = None
    """What the confirmer returned: for a rewrite, the plan the checker
    accepted, or the transformation as written where it refused (Substrait
    JSON). None in a proposal read back from a report's JSON."""
