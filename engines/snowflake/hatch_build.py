"""Build `substrait-check-snowflake` with lake and ship it inside the wheel.

The same scheme as sverify's own `hatch_build.py`: the wheel is tagged
`py3-none-<platform>`, since the Python code is pure and the binary is not.
- A regular wheel gets a stripped copy in `sverify_snowflake/_bin/`.
- An editable install gets a symlink to the lake build, so a later
  `lake build` takes effect without reinstalling.

The Lean package is this directory (`lakefile.lean`). A cold build compiles
all of sverify's Lean packages.

A wheel's checker is built with `-R -Kcheck_generated=true`, so the generated
entries are checked, as in sverify's wheel; sverify reports a checker without
that as one "whose generated proofs are unchecked".

`SVERIFY_SNOWFLAKE_PREBUILT_CHECKER=<path>` takes that binary and skips lake,
for a wheel or an editable install. An editable install without it links
this package's lake build if there is one, and otherwise installs no checker
and runs no lake: sverify's own development environment installs the package
for its writer and runtime, and `checker()` is None until a `lake build` here.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

TARGET = "substrait-check-snowflake"
PREBUILT = "SVERIFY_SNOWFLAKE_PREBUILT_CHECKER"


def platform_tag() -> str:
    machine = platform.machine().lower()
    if sys.platform == "darwin":
        # As sverify: Lean's linker records no real minimum macOS version.
        return "macosx_11_0_arm64" if machine == "arm64" else "macosx_10_15_x86_64"
    if sys.platform == "linux":
        return f"linux_{machine}"
    raise RuntimeError(f"sverify-snowflake wheels are not built on {sys.platform}")


class LakeBuildHook(BuildHookInterface):
    def initialize(self, version: str, build_data: dict) -> None:
        build_data["pure_python"] = False
        build_data["tag"] = f"py3-none-{platform_tag()}"
        if prebuilt := os.environ.get(PREBUILT):
            built = Path(prebuilt).resolve()
        elif version == "editable":
            built = Path(self.root) / ".lake" / "build" / "bin" / TARGET
            if not built.is_file():
                return
        else:
            built = self._lake_build()
        if not built.is_file():
            raise RuntimeError(f"{built} is missing: build {TARGET} first")
        if version == "editable":
            link = Path(self.root) / "src" / "sverify_snowflake" / "_bin" / TARGET
            link.parent.mkdir(exist_ok=True)
            link.unlink(missing_ok=True)
            link.symlink_to(built)
            return
        staged = Path(self.root) / "build" / TARGET
        staged.parent.mkdir(exist_ok=True)
        shutil.copy2(built, staged)
        subprocess.run(["strip", str(staged)], check=True)
        build_data["force_include"][str(staged)] = f"sverify_snowflake/_bin/{TARGET}"

    def _lake_build(self) -> Path:
        repo = Path(self.root)
        if not (repo / "lakefile.lean").is_file():
            # An sdist holds the package, not the Lean project it builds against.
            raise RuntimeError(
                "sverify-snowflake's checker builds from a sverify checkout "
                "(engines/snowflake), not from an sdist; install a wheel, or set "
                f"{PREBUILT}"
            )
        lake = shutil.which("lake") or str(Path.home() / ".elan" / "bin" / "lake")
        if not Path(lake).exists():
            raise RuntimeError(
                f"building sverify-snowflake needs `lake` (install elan) on PATH, or {PREBUILT}"
            )
        # As sverify's wheel: every generated entry's proof checked, so no wheel
        # ships an unchecked table. `-R` applies it over a previous build's setting.
        subprocess.run(
            [lake, "-R", "-Kcheck_generated=true", "build", TARGET], cwd=repo, check=True
        )
        return repo / ".lake" / "build" / "bin" / TARGET
