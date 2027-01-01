"""The `sverify` command (#744): argument parsing, the commands and their
output."""

from __future__ import annotations

import argparse
import contextlib
import difflib
import importlib.util
import io
import json
import math
import os
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, NoReturn

from sverify._hooks import memory_limit
from sverify.cli import _contract, _explain, _findings, _formats, _manifest
from sverify.cli._common import (  # noqa: F401  (re-exported)
    ExitCode,
    UsageError,
    split_target,
)
from sverify.cli._discover import Checked, Discovery, load, neighbours
from sverify.cli._limits import (
    Budget,
    BudgetExceeded,
    memory_limit_from,
    seconds,
    timeout_from,
)
from sverify.cli._sql import load_sql
from sverify.cli._suggest import place

EXIT_CODES = "exit codes, from the best to the worst:\n" + "\n".join(
    f"  {c.value}  {c.meaning}" for c in ExitCode
)
#: The version of the JSON document every command prints (`schemas/cli.schema.json`).
#: Format 1, before 1.0, named a write's `inserts` and `deletes` `inserted` and
#: `deleted` (#2345).
FORMAT = 2
FORMATS = ("text", "json")
#: `check` also writes its findings for CI.
CHECK_FORMATS = (*FORMATS, "github", "sarif", "junit")


#: With several targets in JSON or SARIF, each target's output until all are
#: combined, and the one being written: a hard stop prints what there is.
_collected: tuple[list[str], io.StringIO] | None = None

#: What `--fix` and `--diff` say when they have fixes (#881 1.4, ruling 219 D4).
NARROWS = "These preconditions narrow the input each node accepts: its sources must meet them."


def _version() -> str:
    import sverify

    return sverify.__version__


# What the commands report.


def _item(c: Checked) -> dict[str, Any]:
    r = c.report
    return {
        "name": c.name,
        "nodes": c.nodes,
        "status": c.status,
        "relaxations": c.relaxations,
        "summary": r._plain_contract(c.params) if r is not None else None,
        "links": c.links,
        "report": json.loads(r.to_json()) if r is not None else None,
    }


def _error(code: str, e: BaseException | str, kind: str | None = None) -> dict[str, Any]:
    message = e if isinstance(e, str) else str(e)
    error = {
        "code": code,
        "type": kind or (type(e).__name__ if not isinstance(e, str) else "Error"),
        "message": message,
    }
    if (issue := getattr(e, "issue", None)) is not None:
        error["issue"] = issue
    return error


def _classify(e: BaseException) -> tuple[int, str]:
    """The exit code and the error's code for an exception: a `SverifyError`'s
    own `code`, which `sverify explain` explains (#3620)."""
    try:
        from sverify.errors import (
            AuditError,
            MemoryLimitError,
            PostconditionError,
            PreconditionError,
            SverifyError,
            UnsupportedError,
            VerificationError,
        )
    except Exception:  # noqa: BLE001 - the import failure is the error being classified (#1585)
        return ExitCode.ERROR, "error"

    if isinstance(e, BudgetExceeded):
        return ExitCode.BUDGET, MemoryLimitError.code if e.what == "memory" else "timeout"
    if isinstance(e, UsageError):
        return ExitCode.USAGE, "usage"
    if not isinstance(e, SverifyError):
        return ExitCode.ERROR, "error"
    if isinstance(e, MemoryLimitError):
        return ExitCode.BUDGET, e.code
    if isinstance(e, UnsupportedError):
        return ExitCode.UNSUPPORTED, e.code
    if isinstance(e, VerificationError | PreconditionError | PostconditionError | AuditError):
        return ExitCode.NOT_PROVED, e.code
    return ExitCode.ERROR, e.code


class Check:
    """A check of a file: what `check` prints in every format."""

    def __init__(
        self, d: Discovery, target: str | None, budget: Budget, require_proved: bool = False
    ):
        self.d, self.target, self.budget = d, target, budget
        self.require_proved = require_proved
        self.checked = d.checked if target is None else d.select(target)
        unchecked = d.unchecked if target is None else [t for t in d.unchecked if t == target]
        self.unchecked = unchecked
        self.error: dict[str, Any] | None = None
        self._uses: list[tuple[str, Any]] | None = None
        self.drift: dict[str, Any] | None = None
        """With `--against-sink`, per stored node, how its contract compares
        with its sink's last committed one; None for a sink with none."""
        self._drift_findings: list[dict[str, Any]] = []
        if d.error is not None:
            self.code, kind = _classify(d.error)
            self.error = _error(kind, d.error)
        elif target is not None and not self.checked and not unchecked:
            found = sorted({*d.nodes, *(c.name for c in d.checked), *d.unchecked})
            text = f"{d.path} has no node or transform {target!r}"
            self.error = _error(
                "usage", text + (f"; it has {', '.join(found)}" if found else ""), "UsageError"
            )
            self.code = ExitCode.USAGE
        elif not self.checked and not unchecked:
            text = f"{d.path} defines no contracted transform (@sverify.transform)"
            self.error = _error("usage", text, "UsageError")
            self.code = ExitCode.USAGE
        elif any(c.status == "unfinished" for c in self.checked):
            self.code = ExitCode.BUDGET
        elif (
            unchecked
            or any(c.status == "not_proved" for c in self.checked)
            or (require_proved and any(c.status == "checked" for c in self.checked))
        ):
            self.code = ExitCode.NOT_PROVED
        else:
            self.code = ExitCode.PROVED
        if budget.exceeded and self.code != ExitCode.BUDGET:
            self.code = ExitCode.BUDGET
            self.error = self.error or _error(
                "timeout",
                f"time budget exceeded ({budget.seconds:g} s); "
                "raise it with `--timeout` or `SVERIFY_TIMEOUT`",
                "BudgetExceeded",
            )

    @property
    def file(self) -> str:
        return str(self.d.path)

    def _selected(self, var: str) -> bool:
        """Whether node `var` is among the target: the target is the variable
        itself, or the transform that built it (`Discovery.select`)."""
        return (
            self.target is None or var == self.target or any(var in c.nodes for c in self.checked)
        )

    def credential_uses(self) -> list[tuple[str, Any]]:
        """Per node variable, the credentials its refresh uses, each
        table and credential once."""
        if self._uses is None:
            self._uses = []
            seen: set[Any] = set()
            for var, node in self.d.nodes.items():
                if not self._selected(var):
                    continue
                try:
                    got = node.credentials()
                except Exception:  # noqa: BLE001 - a listing never fails a check
                    continue
                for u in got:
                    if u not in seen:
                        seen.add(u)
                        self._uses.append((var, u))
        return self._uses

    def findings(self) -> list[dict[str, Any]]:
        out = [f for c in self.checked for f in _findings.of(c, self.d.path)]
        if self.require_proved:
            out += [
                _findings.checked_only(c, self.d.path)
                for c in self.checked
                if c.status == "checked"
            ]
        out += [_findings.unchecked(t, self.d) for t in self.unchecked]
        return out + _findings.credentials(self.credential_uses()) + self._drift_findings

    def compare_sinks(self) -> None:
        """`--against-sink` (#769, ruling 189): each stored node's contract
        against its sink's last committed one. Reads the record, no data. A
        sink that cannot be read is an error of its own (exit 8)."""
        from sverify.io._common import drift
        from sverify.nodes import _Stored

        self.drift = {}
        for var, node in self.d.nodes.items():
            if not self._selected(var) or not isinstance(node, _Stored):
                continue
            try:
                committed = node.sink.contract()
                got = None if committed is None else drift(committed, node)
            except BudgetExceeded:
                raise
            except Exception as e:  # noqa: BLE001 - never reported as unchanged
                self.code, self.error = ExitCode.ERROR, _error("error", f"{var}'s sink: {e}")
                return
            self.drift[var] = None if got is None else got.to_dict()
            if got is None:
                continue
            self._drift_findings += _findings.drift(var, got)
            if any(got.weakened.values()) and self.code == ExitCode.PROVED:
                self.code = ExitCode.NOT_PROVED

    def document(self) -> dict[str, Any]:
        return {
            "file": self.file,
            "target": self.target,
            "items": [_item(c) for c in self.checked],
            "findings": self.findings(),
            "unchecked": self.unchecked,
            "credentials": [{"node": v, **u.to_dict()} for v, u in self.credential_uses()],
            "error": self.error,
            # No limit is 0, as `--timeout 0` says it; JSON has no infinity.
            "budget": {
                "timeout": 0 if math.isinf(self.budget.seconds) else self.budget.seconds,
                "elapsed": round(self.budget.elapsed, 3),
            },
            **({} if self.drift is None else {"drift": self.drift}),
        }

    def text(self, full: bool = False) -> str:
        lines: list[str] = []
        where = self.file + (f":{self.target}" if self.target else "")
        findings = self.findings()
        guarantees: dict[str, list[str]] = {}
        checks: dict[str, list[str]] = {}
        for c in self.checked:
            if c.report is None:
                continue
            s = c.report._plain_contract(c.params)
            if s["guarantees"]:
                guarantees[_label(c.name, c.nodes)] = s["guarantees"]
            if s["checks"]:
                checks[_label(c.name, c.nodes)] = s["checks"]
        if self.checked:
            lines.append(f"Contract of {where}")
            if guarantees:
                lines.append("  The output guarantees:")
                lines += [f"    {k}: {'; '.join(v)}" for k, v in guarantees.items()]
            if checks:
                lines.append("  Each refresh checks on the data:")
                lines += [f"    {k}: {'; '.join(v)}" for k, v in checks.items()]
            uses = self.credential_uses()
            if uses:
                lines.append("  Credentials, by name:")
                lines += [f"    {u}" for _, u in uses]
            shown = [f for f in findings if f["code"] != "unchecked"]
            if shown:
                lines.append("  Not proved:")
                for f in shown:
                    lines.append(
                        f"    {_label(f['item'], f['nodes'])}: {f['message']}  [{f['code']}]"
                    )
                    if "counterexample" in f:
                        lines.append(f"      counterexample: {f['counterexample']}")
            lines.append("")
        for c in self.checked:
            r = c.report
            verdict = r._summary if r is not None else "unfinished: the time budget ran out"
            lines.append(f"{_label(c.name, c.nodes)}: {verdict}")
            if full and r is not None:
                lines += [f"  {line}" for line in r.details().splitlines()[1:]]
                lines += [f"  composition: {m}" for m in c.links]
        lines += [
            f"{t}: not checked, the file never applies it; declare its input schemas with "
            "@sv.transform(schemas=...)  [unchecked]"
            for t in self.unchecked
        ]
        if self.error is not None:
            lines.append(f"{self.error['code']}: {self.error['message']}  [{self.error['code']}]")
        codes = sorted(
            {f["code"] for f in findings} | ({self.error["code"]} if self.error else set())
        )
        if codes:
            more = (
                ""
                if full
                else f"; `sverify check --full {self.file}:<node>` prints a node's report"
            )
            lines.append(
                f"`sverify explain <code>` says what a [code] means ({', '.join(codes)}){more}."
            )
        if not self.checked:  # a node's line has said it otherwise
            lines.append(ExitCode(self.code).status.replace("_", " "))
        return "\n".join(lines)

    def located(self) -> list[dict[str, Any]]:
        """The findings with their file, and the error as one more: what the
        CI formats print."""
        out = [{**f, "file": self.file} for f in self.findings()]
        return out + ([_error_finding(self.file, self.error)] if self.error else [])

    def suites(self) -> dict[str, list[dict[str, Any]]]:
        """JUnit's view: the file is a suite, each node or transform a case that
        fails on an error finding, and each transform the file never applies a
        skipped one."""
        found = self.findings()
        cases = []
        for c in self.checked:
            bad = [
                f
                for f in found
                if (f["item"] == c.name or f["item"] in c.nodes) and f["level"] == "error"
            ]
            case: dict[str, Any] = {"name": _label(c.name, c.nodes), "status": "passed"}
            if bad:
                text = "\n".join(
                    f["message"]
                    + (f"\ncounterexample: {f['counterexample']}" if "counterexample" in f else "")
                    for f in bad
                )
                case |= {"status": "failed", "message": bad[0]["message"], "text": text}
            cases.append(case)
        cases += [
            {"name": t, "status": "skipped", "message": "not checked: the file never applies it"}
            for t in self.unchecked
        ]
        if self.error is not None:
            cases.append(_error_case(self.error))
        return {self.file: cases}

    def render(self, fmt: str, full: bool) -> str:
        if fmt == "github":
            return _formats.github(self.located())
        if fmt == "sarif":
            fixes = {f.transform: f.edits for f in place(Path(self.file), self.checked).fixes}
            return _formats.sarif(self.located(), version=_version(), fixes=fixes)
        if fmt == "junit":
            return _formats.junit(self.suites())
        return self.text(full)


def _error_finding(file: str, error: dict[str, Any]) -> dict[str, Any]:
    return {
        "code": error["code"],
        "level": "error",
        "message": error["message"],
        "item": None,
        "file": file,
    }


def _error_case(error: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": "check",
        "status": "failed",
        "message": error["message"],
        "text": f"{error['code']}: {error['message']}",
    }


def _label(name: str, nodes: list[str]) -> str:
    return name + (f" ({', '.join(nodes)})" if nodes and nodes != [name] else "")


def _emit(args: argparse.Namespace, code: int, result: dict, text: Callable[[], str]) -> int:
    """Print the outcome in `args.format`, and return the exit code."""
    if args.format == "json":
        doc = {
            "format": FORMAT,
            "sverify": _version(),
            "command": args.command,
            "exit": code,
            "status": result.pop("status", ExitCode(code).status),
            **result,
        }
        print(json.dumps(doc, default=str))
    else:
        out = text()
        if out:
            print(out)
    return code


# Commands.


def _load(path: Path, budget: Budget, d: Discovery, args: argparse.Namespace) -> None:
    try:
        with budget.armed():
            if path.suffix == ".sql":
                load_sql(path, d, args.schema, args.dialect, args.semantics)
            else:
                _only_for_sql(args)
                load(path, d, quiet=args.format != "text")
    except BudgetExceeded as e:
        d.error = e


def _only_for_sql(args: argparse.Namespace, this: str = "a Python file") -> None:
    for flag in ("schema", "dialect", "semantics"):
        if getattr(args, flag, None) is not None:
            raise UsageError(f"--{flag} reads a .sql file; this target is {this}")


def _only_for_python(
    args: argparse.Namespace, this: str, flags: Sequence[str] = ("fix", "diff", "against_sink")
) -> None:
    for flag in flags:
        if getattr(args, flag, False):
            raise UsageError(f"--{flag.replace('_', '-')} reads a Python file; this is {this}")


def _on_hard_stop(args: argparse.Namespace, d: Discovery, target: str | None, budget: Budget):
    """What the watchdog prints when the main thread does not stop."""

    def emit() -> None:
        d.error = BudgetExceeded("time", f"{budget.seconds:g} s")
        with contextlib.suppress(Exception):  # print what there is
            d._finish()
        _show(args, Check(d, target, budget))
        if _collected is not None and sys.__stdout__ is not None:
            parts, current = _collected
            sys.__stdout__.write(_combine(args.format, [*parts, current.getvalue()]) + "\n")

    return emit


def _show(
    args: argparse.Namespace, check: Check, extra: dict | None = None, text: str | None = None
) -> int:
    if args.format in ("text", "json"):
        result = {**check.document(), **(extra or {})}
        if check.code == ExitCode.PROVED:
            some_checked = any(c.status == "checked" for c in check.checked)
            result["status"] = "checked" if some_checked else "proved"
        return _emit(args, check.code, result, lambda: text or check.render("text", args.full))
    print(check.render(args.format, args.full))
    return check.code


def _check_file(
    args: argparse.Namespace, path: Path, target: str | None
) -> tuple[Discovery, Check]:
    budget = Budget(timeout_from(args.timeout), lambda: None)
    d = Discovery(path)
    budget.on_hard_stop = _on_hard_stop(args, d, target, budget)
    if not path.is_file():
        raise UsageError(f"{path}: no such file")
    _load(path, budget, d, args)
    check = Check(d, target, budget, getattr(args, "require_proved", False))
    if getattr(args, "against_sink", False):  # each check of the file, also after --fix
        with budget.armed():
            check.compare_sinks()
    return d, check


def cmd_check(args: argparse.Namespace) -> int:
    """`check` of one target, or of several (#2772): each in turn, exiting with
    the worst code. Among several, a `.py` file with nothing to check is
    skipped (#2773)."""
    targets: list[str] = args.target
    if len(targets) == 1:
        return _check_one(argparse.Namespace(**{**vars(args), "target": targets[0]}))
    for flag in ("fix", "diff", "against_sink"):
        if getattr(args, flag):
            raise UsageError(f"--{flag.replace('_', '-')} checks one target, not {len(targets)}")
    global _collected
    combine = args.format in ("json", "sarif", "junit")
    parts: list[str] = []
    worst = 0
    # `--schema`, `--dialect` and `--semantics` are the .sql targets' own: the others
    # of a batch leave them out, where the batch has a .sql target to read them (#4941).
    sql = any(split_target(t)[0].suffix == ".sql" for t in targets)
    try:
        for target in targets:
            one = argparse.Namespace(**{**vars(args), "target": target})
            if sql and split_target(target)[0].suffix != ".sql":
                one.schema = one.dialect = one.semantics = None
            out = io.StringIO()
            if combine:
                _collected = (parts, out)
            with contextlib.redirect_stdout(out) if combine else contextlib.nullcontext():
                code = _check_each(one)
            parts.append(out.getvalue())
            worst = max(worst, code)
    finally:
        _collected = None
    if combine:
        print(_combine(args.format, parts))
    return worst


def _check_each(args: argparse.Namespace) -> int:
    """One of several targets: an error becomes its own outcome, so the others
    still run."""
    try:
        return _check_one(args, skip_empty=True)
    except Exception as e:  # noqa: BLE001 - every outcome has an exit code
        code, kind = _classify(e)
        error = _error(kind, e)
        message = f"{args.target}: {kind}: {e}"
        if args.format in ("github", "sarif", "junit"):
            print(_error_output(args.format, args.target, error))
            return code
        return _emit(args, code, {"file": args.target, "error": error}, lambda: message)


def _error_output(fmt: str, file: str, error: dict[str, Any]) -> str:
    """A target that failed outright, in a CI format."""
    if fmt == "junit":
        return _formats.junit({file: [_error_case(error)]})
    findings = [_error_finding(file, error)]
    return (
        _formats.github(findings)
        if fmt == "github"
        else _formats.sarif(findings, version=_version())
    )


def _combine(fmt: str, parts: list[str]) -> str:
    """Several targets' outputs as one: their JSON documents one per line (each
    as `cli.schema.json` has it), one SARIF log with one run, or one JUnit
    document with every suite."""
    if fmt == "junit":
        suites = [
            p.split("<testsuites>", 1)[1].rsplit("</testsuites>", 1)[0] for p in parts if p.strip()
        ]
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n<testsuites>'
            + "".join(suites)
            + "</testsuites>"
        )
    docs = [json.loads(p) for p in parts if p.strip()]
    if fmt == "json":
        return "\n".join(json.dumps(doc, default=str) for doc in docs)
    if not docs:  # every target skipped
        return _formats.sarif([], version=_version())
    return json.dumps(_formats.merge_sarif(docs), indent=2)


def _check_one(args: argparse.Namespace, skip_empty: bool = False) -> int:
    path, target = split_target(args.target)
    if path.is_dir() or path.name == "dbt_project.yml":
        _only_for_python(args, "a dbt project", ("fix", "diff", "against_sink", "require_proved"))
        _only_for_sql(args, "a dbt project")
        if target is not None:
            raise UsageError(f"a dbt project takes no :<node>, as in {args.target}")
        return _dbt(args, path)
    with neighbours(path):
        return _check_path(args, path, target, skip_empty)


def _check_path(args: argparse.Namespace, path: Path, target: str | None, skip_empty: bool) -> int:
    if path.suffix == ".sql":
        _only_for_python(args, "a .sql file")
    d, check = _check_file(args, path, target)
    if skip_empty and _nothing_to_check(d, check, target):
        note = f"{path}: skipped, it defines no contracted transform"
        if args.format in ("text", "json"):
            return _emit(
                args, ExitCode.PROVED, {"file": str(path), "status": "skipped"}, lambda: note
            )
        return ExitCode.PROVED
    if not (args.fix or args.diff):
        return _show(args, check)
    plan = place(path, check.checked)
    # As bytes: `place` keeps the file's line endings, which a text-mode read
    # or write would translate (`\r\n` to `\n`, `\n` to `\r\n` on Windows).
    before = path.read_bytes().decode("utf-8")
    diff = ""
    if plan.text is not None:
        diff = "".join(
            difflib.unified_diff(
                before.splitlines(keepends=True),
                plan.text.splitlines(keepends=True),
                f"a/{path}".replace("//", "/"),
                f"b/{path}".replace("//", "/"),
            )
        )
    applied = bool(args.fix and plan.text is not None)
    if applied:
        assert plan.text is not None
        path.write_text(plan.text, encoding="utf-8", newline="")
        _, check = _check_file(args, path, target)
    extra = {
        "fixes": [
            {
                "transform": f.transform,
                "requires": f.conditions,
                "placed": f.placed,
                "why": f.why,
            }
            for f in plan.fixes
        ],
        "diff": diff,
        "applied": applied,
    }
    lines = []
    if not plan.fixes:
        other = [
            f"  {c.name}: {h}"
            for c in check.checked
            if c.report is not None
            for h in dict.fromkeys(c.report._all_hints())
        ]
        if other:
            lines.append(
                "No preconditions to add (nothing in `requires` rules these out); "
                "the reports suggest:"
            )
            lines += other
        else:
            lines.append("No preconditions to add: no proof in the file needs one.")
    for f in plan.fixes:
        lines += [f"{f.transform}: requires {p}: {', '.join(cs)}" for p, cs in f.conditions.items()]
        if f.why:
            lines.append(f"  not placed: {f.why}")
    if plan.fixes:
        lines.append(NARROWS)
    if diff:
        lines.append(diff.rstrip("\n"))
    if applied:
        lines += [f"wrote {path}; checked again:", check.text(args.full)]
    elif diff:
        lines.append("`sverify check --fix` writes this.")
    else:
        lines.append(check.text(args.full))
    return _show(args, check, extra, "\n".join(lines))


def _dbt(args: argparse.Namespace, path: Path) -> int:
    """A dbt project: `sverify_dbt.cli check`, run by this interpreter so that it is
    the sverify-dbt this sverify imports, its exit status passed through (#4957)."""
    if importlib.util.find_spec("sverify_dbt") is None:
        message = "a dbt project: install sverify-dbt to check it (pip install sverify-dbt)"
        result = {"file": str(path), "error": _error("usage", message, "UsageError")}
        return _emit(args, ExitCode.USAGE, result, lambda: message)
    project = path if path.is_dir() else path.parent
    flags = [] if args.format == "text" else ["--format", args.format]
    if args.timeout is not None:
        flags += ["--timeout", f"{args.timeout:g}"]
    if args.memory_limit is not None:
        flags += ["--memory-limit", args.memory_limit]
    # Through this process's stdout, which several targets collect.
    done = subprocess.run(
        [sys.executable, "-m", "sverify_dbt.cli", "check", str(project), *flags],
        stdout=subprocess.PIPE,
        encoding="utf-8",
    )
    if args.format == "json" and (why := _dbt_json_problem(done)):
        message = f"sverify-dbt on {project}: {why}"
        # Its own usage error (argparse, with no document) stays one.
        usage = done.returncode == ExitCode.USAGE
        code = ExitCode.USAGE if usage else ExitCode.ERROR
        result = {"file": str(path), "error": _error("usage" if usage else "error", message)}
        return _emit(args, code, result, lambda: message)
    if args.format in ("github", "sarif", "junit") and done.returncode and not done.stdout.strip():
        # A failure that left no document (the project is not compiled): the
        # error stands as one more finding, as for any target (#6005).
        usage = done.returncode == ExitCode.USAGE
        message = f"sverify-dbt on {project}: exited {done.returncode} without output (see stderr)"
        error = _error("usage" if usage else "error", message)
        print(_error_output(args.format, str(path), error))
        return done.returncode
    sys.stdout.write(done.stdout)
    return done.returncode


def _dbt_json_problem(done: subprocess.CompletedProcess[str]) -> str | None:
    """Why `done.stdout` is not the JSON document of a dbt check that ended
    with `done.returncode`: it did not start, crashed, or is another release's."""
    try:
        doc = json.loads(done.stdout)
    except ValueError:
        doc = None
    if not isinstance(doc, dict) or doc.get("exit") != done.returncode:
        return f"exited {done.returncode} without a JSON document that says so (see its stderr)"
    return None


def _nothing_to_check(d: Discovery, check: Check, target: str | None) -> bool:
    """A `.py` file that loaded and defines no transform or node."""
    return (
        target is None
        and d.path.suffix == ".py"
        and d.error is None
        and not check.checked
        and not check.unchecked
    )


def _outcome_code(outcome: str) -> int:
    return {"quarantined": ExitCode.QUARANTINED, "held": ExitCode.HELD}.get(
        outcome, ExitCode.PROVED
    )


def _proof_status(done: Any) -> str:
    """The document's `status` where every row was committed: the worst of
    the nodes' (`StageRefresh.status`)."""
    found = {s.status for s in done.nodes}
    return next(s for s in ("unverified", "checked", "proved") if s in found)


def _memory_note(engine: str | None) -> str | None:
    """The note of `engine`'s store on the memory limit (`Store.limits`),
    where one is set and the engine does not apply it."""
    from sverify import _plugins

    limit = os.environ.get("SVERIFY_MEMORY_LIMIT", "").strip()
    plugin = _plugins.find(engine) if limit and engine is not None else None
    if plugin is None or plugin.store is None:
        return None
    return plugin.store.limits(limit)


def cmd_refresh(args: argparse.Namespace) -> int:
    from sverify._hooks import planned
    from sverify.errors import RouteError, UnverifiedRunError
    from sverify.nodes import _refreshed

    path, target = split_target(args.target)
    if target is None:
        raise UsageError("refresh takes <file>:<node>")
    if not path.is_file():
        raise UsageError(f"{path}: no such file")
    budget = Budget(timeout_from(args.timeout), lambda: None)
    d = Discovery(path)
    budget.on_hard_stop = _on_hard_stop(args, d, target, budget)
    result: dict[str, Any] = {"file": str(path), "target": target, "nodes": [], "error": None}
    if (note := _memory_note(args.engine)) is not None:
        print(f"note: {note}", file=sys.stderr)  # said once
    # Stdout holds the document alone in a machine format: console lineage
    # and the pipeline's own prints go to stderr (#4275).
    out = contextlib.redirect_stdout(sys.stderr) if args.format != "text" else None
    try:
        with planned(budget.disarm), budget.armed(), out or contextlib.nullcontext():
            load(path, d)
            if d.error is not None:
                raise d.error
            node = d.nodes.get(target)
            if node is None:
                have = ", ".join(sorted(d.nodes)) or "none"
                raise UsageError(f"{path} has no node {target!r}; it has {have}")
            # Proofs and planning end where `Group.refresh` has chosen its
            # routes (`sverify._hooks.planned`): the data moves unbounded.
            done = node.refresh(engine=args.engine, audit=args.audit, lineage=args.lineage)
    except BaseException as e:  # noqa: BLE001 - every outcome has an exit code
        if isinstance(e, KeyboardInterrupt | SystemExit):
            raise
        code, kind = _classify(e)
        if isinstance(e, RouteError):
            # Not proved (here or in a node fused into it, ruling 492 A8), or
            # proved with no route to the engine (refused).
            unproved = isinstance(e, UnverifiedRunError) or any(
                c.status == "not_proved" for c in d.select(target)
            )
            code, kind = (
                (ExitCode.NOT_PROVED, "not_proved") if unproved else (ExitCode.REFUSED, "refused")
            )
        result["error"] = _error(kind, _shown(e, args.examples))
        result["error"]["type"] = type(e).__name__
        result["items"] = [_item(c) for c in d.select(target)]
        # The nodes refreshed before the error stay written (K45).
        if (before := _refreshed(e)) is not None:
            result["nodes"] = [_node_json(s, args.examples) for s in before.nodes]
        message = f"{kind}: {result['error']['message']}  [{kind}]"
        return _emit(args, code, result, lambda: message)
    result["nodes"] = [_node_json(s, args.examples) for s in done.nodes]
    outcome = done.outcome
    code = _outcome_code(outcome)
    result["outcome"] = outcome
    result["memory_limit"] = args.memory_limit
    result["status"] = outcome if code != ExitCode.PROVED else _proof_status(done)
    alert = done.alert(rows=args.examples)
    result["alert"] = alert

    def human() -> str:
        return done.summary() + ("" if alert is None else "\n\n" + alert)

    return _emit(args, code, result, human)


def _shown(e: BaseException, examples: bool) -> str:
    """What a refresh's error says in its JSON and output. Without
    `--examples` (no rows of your data), an exception from outside sverify,
    such as a source's own, shows its type alone: its message may quote the
    data (K48). sverify's own messages (its packages' exceptions, an
    engine's too) name counts and conditions."""
    if examples or type(e).__module__.split(".")[0].startswith("sverify"):
        return str(e)
    return (
        f"{type(e).__name__} raised during the refresh; its message is not shown, since it "
        "may hold rows of your data (run with --examples to show it)"
    )


def _node_json(s: Any, examples: bool) -> dict[str, Any]:
    """A node's entry of a refresh (`StageRefresh`) in `refresh.json`: its
    own JSON (`StageRefresh.to_dict`, the credentials it used among it) with
    its one-line summary and route."""
    route = str(s.route) if s.route is not None else None
    return {**s.to_dict(examples=examples), "summary": s.summary(), "route": route}


def cmd_explain(args: argparse.Namespace) -> int:
    text = _explain.explain(args.code)
    if text is None:
        known = ", ".join(sorted(_explain.CODES))
        raise UsageError(f"{args.code!r} is no code of sverify's; the codes are {known}")
    code = _explain.code_of(args.code)
    result = {"code": code, "level": _explain.level_of(code), "text": text}
    return _emit(args, ExitCode.PROVED, result, lambda: f"[{code}] {text}")


#: The command line being parsed: an argument error is written in its `--format`.
_argv: Sequence[str] = ()


def _requested_format(argv: Sequence[str]) -> str:
    for i, arg in enumerate(argv):
        if arg == "--format" and i + 1 < len(argv):
            return argv[i + 1]
        if arg.startswith("--format="):
            return arg.partition("=")[2]
    return "text"


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        command = next((a for a in _argv if a in ("check", "refresh", "explain")), None)
        if command is not None and _requested_format(_argv) == "json":  # JSON for JSON (Z97)
            args = argparse.Namespace(format="json", command=command)
            _emit(args, ExitCode.USAGE, {"error": _error("usage", message, "UsageError")}, str)
            self.exit(ExitCode.USAGE)
        self.print_usage(sys.stderr)
        self.exit(ExitCode.USAGE, f"{self.prog}: error: {message}\n")


def _common(formats: Sequence[str], help: str) -> _Parser:
    """The options every command takes, with the `--format`s it writes."""
    common = _Parser(add_help=False)
    common.add_argument("--format", dest="format", choices=formats, default="text", help=help)
    common.add_argument(
        "--timeout",
        type=seconds,
        default=None,
        help="seconds for proof, planning and checking, never for moving data "
        "(default: $SVERIFY_TIMEOUT or 30, none for a dbt project; 0 turns it off)",
    )
    common.add_argument(
        "--memory-limit",
        default=None,
        help="the data engine's memory limit, such as 2GB: DuckDB's, past which it spills "
        "to disk, and Spark's driver memory; it does not reach Polars "
        "(default: $SVERIFY_MEMORY_LIMIT, else each engine's own)",
    )
    return common


def parser() -> argparse.ArgumentParser:
    common = _common(FORMATS, "text (the default) or json")
    p = _Parser(
        prog="sverify",
        description="Check, fix and run sverify pipelines.",
        epilog=EXIT_CODES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--version", action="version", version=f"sverify {_version()}")
    sub = p.add_subparsers(dest="command", required=True, parser_class=_Parser)
    c = sub.add_parser(
        "check",
        parents=[
            _common(
                CHECK_FORMATS,
                "text (the default), json, or the CI formats github (annotations), sarif, junit",
            )
        ],
        help="prove every transform and node of a file",
        epilog=EXIT_CODES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    c.add_argument(
        "target",
        nargs="+",
        help="file.py, file.py:<node or transform>, file.sql or a dbt project; with several, "
        "each in turn, the worst exit code, and a .py with no transform skipped",
    )
    c.add_argument(
        "--schema",
        metavar="FILE",
        help="for a .sql file: the types of its tables, YAML or JSON, {table: {column: type}}, "
        "each type as the dialect names it",
    )
    c.add_argument("--dialect", help="for a .sql file: `sverify.sql`'s dialect (its default)")
    c.add_argument(
        "--semantics",
        help="for a .sql file: `sverify.sql`'s semantics (its default)",
    )
    c.add_argument("--full", action="store_true", help="print each node's full report")
    fix = c.add_mutually_exclusive_group()
    fix.add_argument(
        "--fix",
        action="store_true",
        help="write the preconditions the proofs need into requires=, then check again; "
        "they narrow the input each node accepts, so its sources must meet them",
    )
    fix.add_argument("--diff", action="store_true", help="show what --fix would write")
    c.add_argument(
        "--require-proved",
        action="store_true",
        help="exit 1 for a node whose postconditions are only checked on the data "
        '(`on_unproved="check"`), as for one that is not proved',
    )
    c.add_argument(
        "--against-sink",
        action="store_true",
        help="compare each stored node's contract with the one its sink last committed: "
        "a committed promise the node no longer proves is contract_weakened (exit 1)",
    )
    c.set_defaults(
        run=cmd_check,
        against_sink=False,
        require_proved=False,
        schema=None,
        dialect=None,
        semantics=None,
    )
    r = sub.add_parser(
        "refresh",
        parents=[common],
        help="run a node and report what changed",
        epilog=EXIT_CODES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    r.add_argument("target", help="file.py:<node>")
    r.add_argument(
        "--engine",
        default=None,
        help="duckdb, polars or spark (default: $SVERIFY_ENGINE, else the only engine installed)",
    )
    r.add_argument("--audit", action="store_true", help="compare every batch with recomputation")
    r.add_argument(
        "--lineage",
        nargs="?",
        const=True,
        default=None,
        metavar="TARGET",
        help="send OpenLineage run events: to a file (JSON lines), 'console', a URL "
        "(Marquez), or without TARGET as openlineage.yml and OPENLINEAGE_* say",
    )
    r.add_argument(
        "--examples",
        action="store_true",
        help="show the rows that broke a condition: up to 10 per source in the JSON's "
        "quarantine examples, and 5 in the alert (rows of your data; off by default)",
    )
    r.set_defaults(run=cmd_refresh, full=False)
    e = sub.add_parser("explain", parents=[common], help="what a [code] of check's output means")
    e.add_argument("code", help="a code from check's output, such as may_be_false")
    e.set_defaults(run=cmd_explain, full=False)
    _contract.add_parser(sub)
    _manifest.add_parser(sub)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    """Run the `sverify` command with `argv` (default: `sys.argv[1:]`) and
    return its exit code (`ExitCode`): 0 proved, or unproved postconditions
    checked on the data without `--require-proved` (a refresh committed every
    row), 1 not proved, 2 usage error, 3 unsupported, 4 refused (no route to
    the engine), 5 time or memory budget exceeded, 6 a refresh quarantined
    rows, 7 a refresh held a node (a condition failed or a run-time check
    fired), 8 error."""
    global _argv
    _argv = sys.argv[1:] if argv is None else argv
    try:
        args = parser().parse_args(argv)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else ExitCode.USAGE
    try:
        with memory_limit(memory_limit_from(args.memory_limit)):
            return args.run(args)
    except BaseException as e:  # noqa: BLE001 - every outcome has an exit code
        if isinstance(e, KeyboardInterrupt | SystemExit):
            raise
        code, kind = _classify(e)
        error = _error(kind, e)
        if args.format in ("github", "sarif", "junit"):  # only `check` takes these
            print(_error_output(args.format, ", ".join(args.target), error))
            return code
        message = f"{kind}: {e}"
        return _emit(args, code, {"error": error}, lambda: message)
