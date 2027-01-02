"""Write `sverify/_lean_tables/`, the snapshot of Lean's tables that Python and
the docs read (#3381).

Maintainer tooling (`sverify_dev`): not in the wheel, and not part of sverify's
API.

Lean's tables are written once, in Lean: the options and the profiles' choices
(`substrait-check --options`), the function rows (`--functions`), the black
boxes (`--black-boxes`) and the issue kinds (`--issues`). The snapshot holds
each export as the checker prints it, in a file named after the export's flag
(`options.json`, …), so a module of the wheel reads the export it needs without
a checker call (`sverify._lean_tables`).

`python -m sverify_dev.lean_tables` (or `--check`) compares the snapshot with the
checker's exports and exits 1 when it is stale; `--write` rewrites it. Rewrite it
after a change to one of the tables. Both go through the registry of generated
text (`sverify_dev.generated`, its `lean-tables` group), where
`python -m sverify_dev.generated --check lean-tables` does the same.
`tests/test_functions.py` runs the comparison against the checker the tests use.

sverify's checker knows Snowflake from its package's manifest, so its entry is a file of that
package, `_lean_table.json` (the entry `lean-snowflake`; `poe regen-snowflake-table`
writes it, and `test_snowflake_profile.py` compares it).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from sverify._checker import checker_path, lean_table


def export(flag: str, checker: Path | None = None) -> Any:
    """The checker's `--<flag>` export, parsed."""
    out = subprocess.run(
        [str(checker or checker_path()), f"--{flag}"],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return json.loads(out.stdout)


def engine_table(engine: str) -> dict:
    """What the checker states of `engine`, from its manifest, that
    `sverify._checker.EngineEntry` holds: the snapshot for a checkout of an engine package
    that hasn't built its manifest."""
    options = lean_table("options")
    profile = options["profiles"][engine]
    return {
        "functions": options["functions"][engine],
        "profile": {k: profile[k] for k in ("context", "settings")},
    }


def render(table: Any) -> str:
    return json.dumps(table, indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="rewrite the snapshot")
    mode.add_argument("--check", action="store_true", help="exit 1 when it is stale (the default)")
    args = parser.parse_args(argv)
    from sverify_dev import generated

    return generated.main(["--write" if args.write else "--check", "lean-tables"])


if __name__ == "__main__":
    sys.exit(main())
