"""Whether `published` holds the notebooks of a newer release than the one being published (#4258).

    python notebooks_guard.py LAST VERSION

Prints `newer` if LAST is newer than VERSION, so the workflow leaves `published` as it is, and
`older` otherwise. A version that does not parse is an error, so the workflow stops and does not
publish over notebooks it could not compare (#6099).
"""

from __future__ import annotations

import sys

from packaging.version import Version


def verdict(last: str, version: str) -> str:
    return "newer" if Version(last) > Version(version) else "older"


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    print(verdict(sys.argv[1], sys.argv[2]))
