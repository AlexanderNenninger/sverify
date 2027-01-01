"""`sverify manifest derive BASE NAME` and `sverify manifest seal FILE` (#6885): an engine's
manifest without a Lean build, by the checker that sverify ships."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


def add_parser(sub: argparse._SubParsersAction) -> None:
    """Add `manifest derive` and `manifest seal` to the command's subparsers."""
    c = sub.add_parser("manifest", help="write an engine's manifest, for the author of a plugin")
    actions = c.add_subparsers(dest="action", required=True)
    d = actions.add_parser(
        "derive",
        help="the manifest of an engine that runs on one of sverify's own",
        description="Write the manifest of the engine NAME, which runs its plans on BASE "
        "(duckdb, polars or spark). It states BASE's versions and behaviour under the new name.",
    )
    d.add_argument("base", metavar="BASE", help="the engine it runs on: duckdb, polars or spark")
    d.add_argument("name", metavar="NAME", help="the engine's own name, in lower case")
    s = actions.add_parser(
        "seal",
        help="seal an engine's manifest that you wrote by hand",
        description="Check an engine's manifest that you wrote by hand and write it with its seal. "
        "Its rows are tested at most: one that names a theorem is refused.",
    )
    s.add_argument("file", metavar="FILE", type=Path, help="the manifest you wrote, as JSON")
    d.set_defaults(ask=lambda args: ["--derive-manifest", args.base, args.name])
    s.set_defaults(ask=lambda args: ["--seal-manifest", str(args.file)])
    for p in (d, s):
        p.add_argument("--output", "-o", type=Path, help="the file to write (default: stdout)")
        p.set_defaults(run=cmd_manifest, format="text", full=False, timeout=None, memory_limit=None)


def cmd_manifest(args: argparse.Namespace) -> int:
    from sverify._checker import bundled_checker
    from sverify.cli._common import ExitCode

    done = subprocess.run(
        [str(bundled_checker()), *args.ask(args)], capture_output=True, text=True, encoding="utf-8"
    )
    if done.returncode != 0:
        sys.stderr.write(done.stderr)
        return ExitCode.USAGE
    if args.output is None:
        sys.stdout.write(done.stdout)
    else:
        args.output.write_text(done.stdout, encoding="utf-8")
    return ExitCode.PROVED
