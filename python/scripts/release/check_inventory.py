"""Check that a directory holds every file of a release's packages (#4257).

    python check_inventory.py VERSION DIR PACKAGE...

with PACKAGE one of `core`, `dbt`, `duckdb`, `polars`, `spark`, `snowflake`.
A publisher downloads artifacts by pattern, so an artifact missing between the
tests and the upload would otherwise publish the rest. Each package needs its
sdist and wheels; `core` and `snowflake` carry a binary, so they need one wheel
per platform the Wheels workflow builds for (Linux x86 and Arm, macOS Arm),
and Snowflake has no sdist.
"""

from __future__ import annotations

import sys
from pathlib import Path

#: A fragment of each platform wheel's tag.
PLATFORMS = ("manylinux*x86_64", "manylinux*aarch64", "macosx*arm64")
#: The distribution each package is released as, and whether the wheels hold a binary.
PACKAGES = {
    "core": ("sverify", True, True),
    "dbt": ("sverify_dbt", False, True),
    "duckdb": ("sverify_duckdb", False, True),
    "polars": ("sverify_polars", False, True),
    "spark": ("sverify_spark", False, True),
    "snowflake": ("sverify_snowflake", True, False),
}


def missing(version: str, directory: Path, packages: list[str]) -> list[str]:
    """The patterns of `packages`' files that `directory` lacks at `version`."""
    lacking = []
    for package in packages:
        name, binary, sdist = PACKAGES[package]
        patterns = (
            [f"{name}-{version}-*{p}*.whl" for p in PLATFORMS]
            if binary
            else [f"{name}-{version}-*.whl"]
        )
        if sdist:
            patterns.append(f"{name}-{version}.tar.gz")
        lacking += [p for p in patterns if not any(directory.glob(p))]
    return lacking


def main(argv: list[str]) -> None:
    if len(argv) < 3 or not set(argv[2:]) <= PACKAGES.keys():
        sys.exit(__doc__)
    lacking = missing(argv[0], Path(argv[1]), argv[2:])
    if lacking:
        sys.exit(f"{argv[1]} lacks: {', '.join(lacking)}")


if __name__ == "__main__":
    main(sys.argv[1:])
