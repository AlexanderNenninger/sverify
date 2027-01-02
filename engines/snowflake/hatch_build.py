"""Print Snowflake's manifest and ship it inside the wheel.

The Lean package is this directory (`lakefile.lean`). Its checker,
`substrait-check-snowflake`, prints `snowflake.json`, which sverify's own checker loads
(`Profile.manifest`), so the wheel holds no binary and serves every platform.

The checker is built with `-R -Kcheck_generated=true`, so the generated entries are
checked. The manifest says so (`header.generated_proofs`) and lists the axioms of its
theorems, and sverify takes its proofs for tests without either: a build whose manifest
says otherwise fails here. A cold build compiles all of sverify's Lean packages.

An editable install runs no lake: it reads the manifest that `poe snowflake-manifest`
writes beside the package's Python code, if there is one. The same file serves a wheel
where `SVERIFY_SNOWFLAKE_MANIFEST` names it.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TARGET = "substrait-check-snowflake"
MANIFEST = ROOT / "src" / "sverify_snowflake" / "snowflake.json"
PREBUILT = "SVERIFY_SNOWFLAKE_MANIFEST"


def checked(text: str) -> str:
    """`text`, a manifest, where its build checked every proof it cites."""
    header = json.loads(text)["header"]
    if header.get("generated_proofs") is not True or not header.get("axioms"):
        raise RuntimeError(
            "Snowflake's manifest doesn't say that its build checked the generated proofs "
            f"(generated_proofs: {header.get('generated_proofs')}, axioms: {header.get('axioms')})"
        )
    return text


def build() -> str:
    """The manifest that the package's checker prints, built with every proof checked."""
    if not (ROOT / "lakefile.lean").is_file():
        # An sdist holds the package, not the Lean project it builds against.
        raise RuntimeError(
            "sverify-snowflake's manifest builds from a sverify checkout "
            f"(engines/snowflake), not from an sdist; install a wheel, or set {PREBUILT}"
        )
    lake = shutil.which("lake") or str(Path.home() / ".elan" / "bin" / "lake")
    if not Path(lake).exists():
        raise RuntimeError(
            f"building sverify-snowflake needs `lake` (install elan) on PATH, or {PREBUILT}"
        )
    # `-R` applies the setting over a previous build's.
    subprocess.run([lake, "-R", "-Kcheck_generated=true", "build", TARGET], cwd=ROOT, check=True)
    checker = ROOT / ".lake" / "build" / "bin" / TARGET
    printed = subprocess.run(
        [str(checker), "--manifest", "snowflake"], capture_output=True, text=True, check=True
    )
    return checked(printed.stdout)


if __name__ == "__main__":
    MANIFEST.write_text(build(), encoding="utf-8")
    print(f"wrote {MANIFEST}", file=sys.stderr)
else:
    from hatchling.builders.hooks.plugin.interface import BuildHookInterface

    class ManifestHook(BuildHookInterface):
        def initialize(self, version: str, build_data: dict) -> None:
            if version == "editable":
                return
            if prebuilt := os.environ.get(PREBUILT):
                text = checked(Path(prebuilt).read_text("utf-8"))
            else:
                text = build()
            staged = ROOT / "build" / MANIFEST.name
            staged.parent.mkdir(exist_ok=True)
            staged.write_text(text, encoding="utf-8")
            build_data["force_include"][str(staged)] = f"sverify_snowflake/{MANIFEST.name}"
