"""`sverify-dbt check <project>`: the report of `sverify_dbt.check`."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from importlib.metadata import version as _version
from pathlib import Path

import duckdb
from sverify.cli import ExitCode, budget
from sverify.errors import MemoryLimitError, UnsupportedError

from sverify_dbt import formats
from sverify_dbt.check import check
from sverify_dbt.manifest import ProjectError
from sverify_dbt.result import CheckResult

#: The exit codes of `sverify check` (`sverify.cli.ExitCode`), those a dbt check
#: gives: a model refused (`--fail-on refused`) or the check unsupported is 3.
#: This `REFUSED` is a model sverify cannot read, `ExitCode.UNSUPPORTED` (3); it is
#: not `ExitCode.REFUSED` (4), a proved node with no route to the engine.
NOT_PROVED, USAGE, REFUSED, BUDGET, ERROR = (
    ExitCode.NOT_PROVED,
    ExitCode.USAGE,
    ExitCode.UNSUPPORTED,
    ExitCode.BUDGET,
    ExitCode.ERROR,
)


def _hard_stop() -> None:
    """The check did not stop in time: end the process."""
    print("sverify-dbt: time budget exceeded", file=sys.stderr)
    os._exit(BUDGET)


def _out_of_memory(e: BaseException) -> bool:
    """Whether `e`, or an exception it was raised from, is DuckDB running out of
    its `memory_limit`."""
    seen: set[int] = set()
    cur: BaseException | None = e
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, duckdb.OutOfMemoryException):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


def _render(result: CheckResult, fmt: str, code: int = 0) -> str:
    if fmt == "json":
        return json.dumps(result.to_dict(code), indent=2)
    if fmt == "github":
        return formats.github(result)
    if fmt == "sarif":
        return formats.sarif(result, _version("sverify-dbt"))
    if fmt == "junit":
        return formats.junit(result)
    return str(result)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="sverify-dbt",
        description="Prove a dbt project's tests and contracts with sverify, "
        "before the models run.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser(
        "check",
        help="check the tests and contracts of a compiled project",
        description="Check the tests and contracts of a dbt project. Run `dbt compile` first: "
        "this reads target/manifest.json, and target/catalog.json if there is one.",
    )
    c.add_argument("project", nargs="?", default=".", help="the dbt project's directory")
    c.add_argument("--target-path", default="target", help="the target directory (default target)")
    c.add_argument("--select", "-s", nargs="+", metavar="MODEL", help="models to report on")
    c.add_argument(
        "--format",
        dest="format",
        choices=["text", "json", "github", "sarif", "junit"],
        default="text",
        help="text (the default), json, or for CI: github (annotations), sarif, junit",
    )
    c.add_argument(
        "--selectors",
        nargs="?",
        const="selectors.yml",
        metavar="FILE",
        help="add the selector sverify_proved (the proved tests) to FILE, relative to the "
        "project (default selectors.yml), for `dbt build --exclude selector:sverify_proved`",
    )
    c.add_argument(
        "--counterexamples",
        type=int,
        default=200,
        metavar="N",
        help="small inputs to try per unproved test (default 200; 0 skips the search)",
    )
    c.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="seconds for the whole project check (default: $SVERIFY_TIMEOUT, else no limit); "
        f"exit {ExitCode.BUDGET.value} past it",
    )
    c.add_argument(
        "--memory-limit",
        default=None,
        help="DuckDB's memory limit, such as 2GB, past which it spills to disk "
        "(default: $SVERIFY_MEMORY_LIMIT, else DuckDB's own); "
        f"exit {ExitCode.BUDGET.value} past it",
    )
    c.add_argument(
        "--fail-on",
        choices=["contract", "unproved", "refused", "never"],
        default="contract",
        help="exit 1 on a contract that does not match or a constraint not proved "
        "(contract, the default); unproved: also on any test not proved; refused: all of "
        "that, and exit 3 when a model was refused (sverify cannot read it); or never",
    )
    g = sub.add_parser(
        "suggest",
        help="print the tests sverify suggests adding, as dbt YAML",
        description="Check the project, then print the tests that would let sverify prove "
        "more, as a dbt properties file to merge into the project's YAML: what each model "
        "needs, and the input tests under which an unproved test would hold.",
    )
    g.add_argument("project", nargs="?", default=".", help="the dbt project's directory")
    g.add_argument("--target-path", default="target", help="the target directory (default target)")
    g.add_argument("--select", "-s", nargs="+", metavar="MODEL", help="models to check")
    g.add_argument("--output", "-o", metavar="FILE", help="write the YAML to FILE")
    args = parser.parse_args(argv)
    if args.command == "check" and args.selectors and args.select:
        parser.error("--selectors needs a check of the whole project: drop --select")
    if args.command == "suggest":
        return _suggest(args)
    try:
        # Off unless asked for: a project check is many models, and no limit
        # existed before; `sverify check`'s 30 s is per file.
        if args.memory_limit is not None:
            if not re.fullmatch(r"\s*\d+(\.\d+)?\s*[A-Za-z]*\s*", args.memory_limit):
                raise ValueError(
                    f"memory limit {args.memory_limit!r}: give a size such as 512MB or 2GB"
                )
            os.environ["SVERIFY_MEMORY_LIMIT"] = args.memory_limit.strip()
        with budget(args.timeout, default_timeout=0.0, on_hard_stop=_hard_stop):
            result = check(
                args.project,
                target_path=args.target_path,
                select=args.select,
                counterexamples=args.counterexamples,
            )
    except TimeoutError as e:
        return _fail(BUDGET, "timeout", e, args)
    except UnsupportedError as e:
        return _fail(REFUSED, e.code, e, args)
    except (ProjectError, ValueError) as e:
        return _fail(USAGE, "usage", e, args)
    except Exception as e:
        # sverify raises MemoryLimitError; the project's own DuckDB connection,
        # which describes the project's models, raises DuckDB's error.
        if isinstance(e, MemoryLimitError):
            return _fail(BUDGET, e.code, e, args)
        if _out_of_memory(e):
            msg = (
                f"DuckDB ran out of memory describing the project's models ({e}): "
                "raise SVERIFY_MEMORY_LIMIT or --memory-limit (such as 4GB)"
            )
            return _fail(BUDGET, "memory_limit", e, args, msg)
        return _fail(ERROR, "error", e, args, f"error: {type(e).__name__}: {e}")
    code = _exit_code(result, args.fail_on)
    # Written before anything is printed, so a failed write is the one outcome (Q58).
    path = None
    if args.selectors:
        try:
            path = result.write_selectors(Path(args.project) / args.selectors)
        except Exception as e:
            return _fail(ERROR, "error", e, args, f"could not write the selectors: {e}")
    print(_render(result, args.format, code))
    if args.fail_on != "never":
        for m in result.refused_contracts:
            print(
                f"sverify-dbt: {m.name} has an enforced contract that was not checked: "
                f"the model was refused ({m.refused})",
                file=sys.stderr,
            )
    if path:
        n = len(result.selector()["definition"].get("union", []))
        print(
            f"\nwrote the selector sverify_proved ({n} test(s)) to {path}; run "
            "`dbt build --exclude selector:sverify_proved` to skip them",
            file=sys.stderr,
        )
    return code


def _fail(
    code: int, kind: str, e: BaseException, args: argparse.Namespace, message: str | None = None
) -> int:
    """Report a failed check: a line on stderr and, under `--format json`, the
    envelope with its `error` (`cli.schema.json`) on stdout."""
    message = message or str(e)
    print(f"sverify-dbt: {message}", file=sys.stderr)
    if args.format == "json":
        from importlib.metadata import version

        from sverify_dbt.result import EXIT_STATUS

        err = {"code": kind, "type": type(e).__name__, "message": message}
        doc = {
            "format": 2,
            "sverify": version("sverify"),
            "command": "check",
            "exit": code,
            "status": EXIT_STATUS[code],
            "file": args.project,
            "error": err,
        }
        print(json.dumps(doc, indent=2))
    return code


def _exit_code(result: CheckResult, fail_on: str) -> int:
    """1 where something is not proved (`--fail-on`), else 3 where a model is
    refused and `--fail-on refused` asks, else 0. A refused model's tests are
    not checked, and its reason is the refusal; but a refused model with an
    enforced contract fails the contract gate, since its contract is unchecked
    (#1995)."""
    if fail_on == "never":
        return 0
    failed = bool(result.contract_errors or result.unproved_constraints or result.refused_contracts)
    if fail_on in ("unproved", "refused"):
        failed = (
            failed
            or any(
                m.by_status("not_proved") or (not m.refused and m.by_status("not_checked"))
                for m in result.models
            )
            or bool(result.project_tests)
        )  # never checked (#3723)
    if failed:
        return NOT_PROVED
    if fail_on == "refused" and any(m.refused for m in result.models):
        return REFUSED
    return 0


def _suggest(args: argparse.Namespace) -> int:
    try:
        result = check(
            args.project, target_path=args.target_path, select=args.select, counterexamples=0
        )
    except (ProjectError, ValueError) as e:
        print(f"sverify-dbt: {e}", file=sys.stderr)
        return 2
    text = result.suggestions_yaml()
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        n = len(result.suggestions())
        print(f"wrote {n} suggested test(s) to {args.output}", file=sys.stderr)
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
