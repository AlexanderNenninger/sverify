"""What this sverify is: its installed version and the checker protocol it
speaks (#730: below the checker and the reports that record them).

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release.
"""

from collections.abc import Iterable
from importlib.metadata import PackageNotFoundError, version

try:
    VERSION: str = version("sverify")
except PackageNotFoundError:  # a source tree without an install
    VERSION = "0+unknown"

#: The checker protocol this sverify speaks: `protocol` in `SubstraitCheck.lean`,
#: bumped with it whenever a mode's output changes shape, sverify starts reading
#: a new key or row of it, the plans the checker writes change (#3843), or a
#: proof is corrected so that a verdict changes (#4990).
PROTOCOL = 7

#: The plugin interface revision: what `ProfilePlugin` takes and what an engine
#: package imports from sverify. Each engine package checks it at import, since
#: a build from main carries the release's version and an `==` pin cannot tell
#: the two apart (#1585). Bump it with an incompatible change to either (ruling
#: 416). A new member is additive, and keeps the number, only if a plugin
#: without it behaves as before, nothing is claimed for it, and its default is
#: the conservative reading. A member whose absence would weaken a check, or a
#: change to what an existing member means, bumps it.
#: 19: `Runtime.run_version`, without which a run on an engine whose version
#: only a connection tells skipped D70's check (#4992). `Runtime.refuse_plan`
#: is additive: a runtime without it is refused nothing at the route, as before
#: (#4359).
PLUGIN_API = 19

#: The column of a weighted table that holds each row's copies (int64),
#: negative for a change that deletes them (`sverify._weighted`): part of the
#: plugin interface (`sverify.profiles.WEIGHT`).
WEIGHT = "__weight"


def fresh(base: str, taken: Iterable[str]) -> str:
    """`base`, or `base` with a number added: a name for a temporary column that
    none of `taken`, the user's columns beside it, has (#4322)."""
    names = set(taken)
    name, i = base, 1
    while name in names:
        name, i = f"{base}_{i}", i + 1
    return name
