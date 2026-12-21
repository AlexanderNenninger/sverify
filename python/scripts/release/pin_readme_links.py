"""Point the PyPI pages' links at a release's tag.

PyPI shows each package's README as it was built. Their links to the
repository say `blob/main/` or `tree/main/`, and main moves on, so a user of an
older release follows them into docs for behaviour they don't have. The
release's version bump pins them to the tag; the merge back into main unpins
them:

    python scripts/release/pin_readme_links.py 0.9.0            # blob/main -> blob/v0.9.0
    python scripts/release/pin_readme_links.py 0.9.0 --unpin    # blob/v0.9.0 -> blob/main

A link already on an earlier tag, as on a release branch after its first
release, moves to the new one, so a patch release pins `blob/v0.9.0/` to
`blob/v0.9.1/`, and `--unpin` takes any tag back to main.

Only links into this repository change. The molab links read the `published`
branch, which `publish_notebooks.py` keeps at the release.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

REPO = "https://github.com/AlexanderNenninger/sverify"
ROOT = Path(__file__).resolve().parents[3]
#: The README of each package that goes to PyPI: its `readme`, the PyPI page.
READMES = tuple(
    ROOT / p
    for p in (
        "python/README.md",
        "dbt/README.md",
        "engines/duckdb/README.md",
        "engines/polars/README.md",
        "engines/spark/README.md",
        "engines/snowflake/README.md",
    )
)
_LINK = re.compile(re.escape(REPO) + r"/(blob|tree)/(main|v[0-9][^/\s]*)/")


def pin(text: str, version: str, *, unpin: bool = False) -> str:
    """`text` with the repository's `blob` and `tree` links, on main or any
    release's tag, on the tag `v<version>`, or back on main when `unpin`."""
    ref = "main" if unpin else "v" + version
    return _LINK.sub(lambda m: f"{REPO}/{m[1]}/{ref}/", text)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("version", help="the release's version, without the v")
    ap.add_argument("--unpin", action="store_true", help="point the links back at main")
    ap.add_argument(
        "--readme", type=Path, action="append", help="a README to pin (default: every package's)"
    )
    args = ap.parse_args()
    for readme in args.readme or READMES:
        text = readme.read_text(encoding="utf-8")
        readme.write_text(pin(text, args.version, unpin=args.unpin), encoding="utf-8")


if __name__ == "__main__":
    main()
