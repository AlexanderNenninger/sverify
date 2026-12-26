"""The faults of earlier releases that can leave a stored table wrong where
nothing in the plan or the record shows it (ruling 563, amendment B).

Each row names a fault by its issue, the kinds of source it needs and the
first release of each release line that fixes it. A node resumed from a record
that an affected release wrote is marked (`Contract.unchecked`), told once in
the report, and cleared by an audited refresh on a release that fixes it.
`action` says what the first refresh does about a row: `"tell"` marks the
table; `"compute"` computes it again through an entry of
`incremental.MEANING_CHANGES`, which the row names. A fault that shows in every
table of a shape belongs in `MEANING_CHANGES` alone.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

#: The kinds of source (`kinds_of`).
KINDS = ("delta", "iceberg", "static", "files", "query", "own")


@dataclass(frozen=True)
class Fault:
    """One fault of earlier releases."""

    issue: int
    """The issue that names the fault, as a user sees it (`#5711`)."""
    what: str
    """What can have happened to a stored table, in one clause."""
    kinds: tuple[str, ...]
    """The kinds of source the fault needs: a node with none of them has none."""
    fixed: tuple[str, ...]
    """The first release of each release line that fixes it (`"0.13.0"`)."""
    action: Literal["tell", "compute"] = "tell"
    since: str | None = None
    """The first release that has the fault; None where it is always there."""
    entry: str | None = None
    """For `"compute"`: the entry of `MEANING_CHANGES` that computes the node again."""

    @property
    def label(self) -> str:
        return f"#{self.issue}"


FAULTS: tuple[Fault, ...] = (
    Fault(
        issue=5711,
        what="a new node was built over the same source object as an earlier one after its table "
        "was dropped and created again (or the second of two nodes sharing one kept running), so "
        "the sink holds rows of the old table",
        kinds=("delta", "iceberg"),
        fixed=("0.13.0",),
    ),
    Fault(
        issue=5712,
        what="a source of your own returned tuples after changing the order of its columns, "
        "so two columns of the sink are swapped",
        kinds=("own",),
        fixed=("0.13.0",),
    ),
)
"""Every fault, both actions: the index that the upgrading notes' list of faults
in stored tables is written from. Add one row for a new fault."""


def kinds_of(source: object) -> frozenset[str]:
    """The kinds of `source`, by its class and the classes it extends."""
    names = {c.__name__ for c in type(source).__mro__}
    found = {
        kind
        for cls, kind in (
            ("DeltaSource", "delta"),
            ("IcebergSource", "iceberg"),
            ("StaticSource", "static"),
            ("_Files", "files"),
            ("_Query", "query"),
        )
        if cls in names
    }
    return frozenset(found or {"own"})


def release_of(text: str | None) -> tuple[int, int, int] | None:
    """`"0.12.1"` as numbers; a suffix such as `.dev0` is ignored. None where
    there is no release to read."""
    m = re.match(r"(\d+)\.(\d+)(?:\.(\d+))?", text or "")
    return None if m is None else (int(m[1]), int(m[2]), int(m[3] or 0))


def _has(fault: Fault, release: tuple[int, int, int] | None) -> bool:
    """Whether a node written by `release` can carry `fault`."""
    if release is None:
        return True  # a record without its writer's release: every fault of its kinds
    if fault.since is not None and release < (release_of(fault.since) or (0, 0, 0)):
        return False
    fixes = sorted(f for f in map(release_of, fault.fixed) if f is not None)
    for fix in fixes:
        if release[:2] == fix[:2]:
            return release < fix  # its own line has a fix
    if not fixes:
        return True
    return release[:2] < fixes[0][:2]  # no fix in its line: affected where older than the first


def affected(writer: str | None, kinds: Iterable[str]) -> list[Fault]:
    """The faults of `FAULTS` that a record written by sverify `writer` can
    have, for a node reading these `kinds` of source."""
    release, wanted = release_of(writer), set(kinds)
    return [f for f in FAULTS if wanted & set(f.kinds) and _has(f, release)]


def marks(writer: str | None, earlier: Sequence[str], kinds: Iterable[str], now: str) -> list[str]:
    """The labels a record written now carries: those of the earlier record,
    plus the faults its writer can have and this release (`now`) does not,
    for a node reading these `kinds` of source. Only `"tell"` rows mark."""
    here = release_of(now)
    new = [f.label for f in affected(writer, kinds) if f.action == "tell" and not _has(f, here)]
    return sorted({*earlier, *new})


def told(labels: Sequence[str], writer: str | None) -> str:
    """The report's line for a table marked `labels`, one for the sink."""
    by_label = {f.label: f for f in FAULTS}
    what = "; ".join(f"{k}: {by_label[k].what}" for k in labels if k in by_label)
    who = f"sverify {writer}" if writer else "an earlier sverify"
    return (
        f"{who} stored this node, and these faults of it can leave its rows wrong: {what}. "
        "Nothing was recomputed; `refresh(audit=True)` checks the table"
    )


def cause(labels: Sequence[str]) -> str:
    """What a failed audit adds for a table marked `labels`: the faults that
    can be why it differs."""
    by_label = {f.label: f for f in FAULTS}
    what = "; ".join(f"{k}: {by_label[k].what}" for k in labels if k in by_label)
    return f" The table is marked with faults of earlier releases that can be the cause ({what})."


MARK = "sverify.unchecked"
"""The table property that carries the mark, beside the record: Delta's
configuration and Iceberg's table properties. A sink with no place for a
property has no mark."""


def mark_text(labels: Sequence[str], at: int) -> str:
    """The property's value: the marked faults, and the epoch of the record
    they were set at (`Contract.epoch`)."""
    import json

    return json.dumps({"faults": sorted(labels), "at": at})


def faults_of(text: str | None) -> list[str]:
    """The faults a property value names."""
    import json

    try:
        return [] if text is None else sorted(json.loads(text)["faults"])
    except (ValueError, KeyError, TypeError):
        return []


def carried(
    text: str | None, writer: str | None, epoch: int, kinds: Iterable[str], now: str
) -> list[str]:
    """The marks a node resumed from a record has: the property's `text` is
    authoritative for the record it was set at (also an empty list, which an
    audit wrote); for a record written since, an affected release may have
    written it, so its faults are added (`marks`)."""
    import json

    earlier: list[str] = []
    at = None
    if text is not None:
        try:
            data = json.loads(text)
            earlier, at = list(data["faults"]), data.get("at")
        except (ValueError, KeyError, TypeError):
            earlier = []
    if text is not None and at == epoch:
        return sorted(earlier)
    return marks(writer, earlier, kinds, now)
