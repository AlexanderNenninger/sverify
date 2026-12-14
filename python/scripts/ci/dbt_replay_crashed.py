"""Whether the dbt replay's output shows a crash (#859, #4196): a traceback, or
a proved test whose record is gone (a project that crashes loses all its
records, unsound ones too).

A traceback Python prints under "Exception ignored in" (or "Exception
ignored while …" in newer CPython), for an exception
raised where nothing can catch it (a `__del__` during garbage collection, as
Ibis's `Comparable.__del__` does now and then), is no crash: the replay goes
on and its outcomes stand.

Usage: `python3 dbt_replay_crashed.py replay.txt`; exits 1 on a crash, else 0.
"""

import re
import sys
from collections.abc import Iterable

TRACEBACK = "Traceback (most recent call last)"
IGNORED = "Exception ignored"  # "… in", and newer CPython's "… while …"
#: A proved test whose record the run lost: `name: proved/pass -> None/None`.
LOST = re.compile(r": proved/\S* -> None/None$")


def crashed(lines: Iterable[str]) -> bool:
    """Whether `lines`, the replay's output, show a crash."""
    previous = ""
    for line in lines:
        line = line.rstrip("\n")
        if line.startswith(TRACEBACK) and not previous.startswith(IGNORED):
            return True
        if LOST.search(line):
            return True
        if line.strip():
            previous = line
    return False


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8", errors="replace") as f:
        sys.exit(1 if crashed(f) else 0)
