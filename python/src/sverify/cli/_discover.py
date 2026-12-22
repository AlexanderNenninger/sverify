"""Discovery: import a pipeline's Python file without running it, and
collect the proof of every contracted transform it applies (#744)."""

from __future__ import annotations

import contextlib
import importlib.util
import inspect
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, Literal

from sverify._hooks import Collected, collecting
from sverify.cli._common import UsageError
from sverify.cli._limits import BudgetExceeded

if TYPE_CHECKING:
    from collections.abc import Iterator

    from sverify import ContractedTransform, Node, Report

Status = Literal["proved", "checked", "not_proved", "unfinished"]


@dataclass
class Checked:
    """One application of a contracted transform in the file, and its proof.

    Attributes:
        name: The transform's name.
        nodes: The file's variables that hold the node this application
            built (empty when no variable does, or it built an Ibis table).
        report: The `sverify.Report` of its postconditions; None when the
            budget ran out before it was proved.
        links: Why a precondition on another transform's result does not
            follow from that transform's guarantees, one message each.
        params: For each input table the report names, the parameter of
            the transform that reads it.
        transform: The `sverify.ContractedTransform`.
    """

    name: str
    nodes: list[str]
    report: Report | None
    links: list[str]
    params: dict[str, str]
    transform: ContractedTransform

    @property
    def status(self) -> Status:
        """`"proved"`; `"checked"`, when every postcondition it does not
        prove is checked on the data at each refresh
        (`on_unproved="check"`) and nothing else is missing;
        `"not_proved"`; or `"unfinished"`, when the budget ran out first."""
        r = self.report
        if r is None:
            return "unfinished"
        if self.links:
            return "not_proved"
        if r._proved:
            return "proved"
        return "checked" if r._verified else "not_proved"

    @property
    def relaxations(self) -> list[str]:
        """The settings of the transform that weaken its gate, as written in
        the file: `on_unproved="check"` or `"warn"`, `on_inferred="warn"`,
        `"ignore"` or `"off"` (the default is `"error"`), and
        `check_requires=False`. A CI step diffs them between base and head."""
        t = self.transform
        out = [f'on_unproved="{t.on_unproved}"'] if t.on_unproved != "error" else []
        if t.on_inferred != "error":
            out.append(f'on_inferred="{t.on_inferred}"')
        if not t.check_requires:
            out.append("check_requires=False")
        return out


@dataclass
class Discovery:
    """What `discover` found in a file.

    Attributes:
        path: The file.
        checked: Each application of a contracted transform, in the order
            the file made them.
        unchecked: Contracted transforms the file defines but never
            applies and declares no input schemas for
            (`sverify.transform(schemas=)`): they have nothing to be
            proved on.
        nodes: The file's nodes, by variable name.
        transforms: The file's contracted transforms, by variable name.
        error: What stopped the import, if anything (a refusal,
            `sverify.errors.UnsupportedError`; an error of the file's own).
        module: The imported module, if the import finished.
    """

    path: Path
    checked: list[Checked] = field(default_factory=list)
    unchecked: list[str] = field(default_factory=list)
    nodes: dict[str, Node] = field(default_factory=dict)
    transforms: dict[str, ContractedTransform] = field(default_factory=dict)
    error: BaseException | None = None
    module: ModuleType | None = None
    _collected: list[Collected] = field(default_factory=list, repr=False)

    def select(self, target: str) -> list[Checked]:
        """The applications that built node `target` (a variable of the
        file) or applied the transform named `target`."""
        return [c for c in self.checked if target in c.nodes or c.name == target]

    def _finish(self) -> None:
        """Turn the collected calls into `checked`, naming nodes by the
        file's variables."""
        by_report: dict[int, list[str]] = {}
        for var, node in self.nodes.items():
            try:
                report = node.report
            except Exception:  # noqa: BLE001 - a node that cannot say is unnamed
                report = None
            if report is not None:
                by_report.setdefault(id(report), []).append(var)
        # A transform applied twice to the same inputs has one (cached)
        # report: one entry.
        seen: set[tuple[int, int]] = set()
        self.checked = []
        stopped = self.error is not None and not isinstance(self.error, BudgetExceeded)
        for c in self._collected:
            if c.report is None and stopped:  # the transform raised: its error is the file's
                continue
            if c.report is not None:
                key = (id(c.transform), id(c.report))
                if key in seen:
                    continue
                seen.add(key)
            nodes = by_report.get(id(c.report), []) if c.report is not None else []
            links = [str(e) for e in c.links]
            self.checked.append(
                Checked(c.transform.name, nodes, c.report, links, dict(c.params), c.transform)
            )
        applied = {id(c.transform) for c in self._collected}
        self.unchecked = [
            t.name for t in dict.fromkeys(self.transforms.values()) if id(t) not in applied
        ]


def load(
    path: str | Path,
    out: Discovery | None = None,
    *,
    quiet: bool = False,
    everywhere: bool = True,
) -> Discovery:
    """Import the file at `path` within `collecting`, into `out` (which
    holds what was collected so far, should the import be stopped). With
    `quiet`, what the file prints goes to stderr: stdout is a document.
    `everywhere` is `collecting`'s: a library caller passes False."""
    path = Path(path)
    out = out if out is not None else Discovery(path)
    if not path.is_file():
        raise FileNotFoundError(f"{path}: no such file")
    if path.suffix != ".py":
        raise UsageError(
            f"{path}: sverify check reads Python and SQL files; check a dbt project "
            "through `sverify-dbt check`"
        )
    name = f"_sverify_cli_{abs(hash(str(path.resolve())))}"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{path}: not a Python file")
    module = importlib.util.module_from_spec(spec)
    folder = str(path.resolve().parent)
    sys.path.insert(0, folder)
    sys.modules[name] = module
    try:
        with collecting(everywhere=everywhere) as collected:
            out._collected = collected
            try:
                with contextlib.redirect_stdout(sys.stderr) if quiet else contextlib.nullcontext():
                    spec.loader.exec_module(module)
                out.module = module
            except (Exception, SystemExit) as e:  # noqa: BLE001 - reported, with what was found before it
                out.error = _exited(path, e)
            finally:
                _scan(module, out)
                if out.error is None:
                    _check_declared(out)
                out._finish()
    finally:
        if sys.path and sys.path[0] == folder:
            sys.path.pop(0)
    return out


@contextlib.contextmanager
def neighbours(path: str | Path) -> Iterator[None]:
    """One target's check with its folder first on `sys.path`: the modules it
    imports from there, also lazily inside a condition or a sink while the
    check runs, are its own. At the end they leave `sys.modules` again, and
    any they displaced come back, so the next target imports its own
    neighbours of the same name (#4274)."""
    folder = str(Path(path).resolve().parent)
    before = dict(sys.modules)
    sys.path.insert(0, folder)
    try:
        yield
    finally:
        if folder in sys.path:
            sys.path.remove(folder)
        _forget_neighbours(before, Path(folder))


def _exited(path: Path, error: BaseException) -> BaseException:
    """A file's `SystemExit` as an error of the file's own (exit 8): it ends
    that target's check, not the command."""
    if isinstance(error, SystemExit):
        return RuntimeError(f"{path} exited while it was checked (SystemExit({error.code!r}))")
    return error


def _forget_neighbours(before: dict[str, ModuleType], folder: Path) -> None:
    """Take the modules imported from `folder` since `before` out of
    `sys.modules`, and put back any they displaced. The transforms keep the
    modules they use."""
    for mod, module in list(sys.modules.items()):
        if before.get(mod) is not module and _found_in(mod, module, folder):
            if mod in before:
                sys.modules[mod] = before[mod]
            else:
                del sys.modules[mod]


def _found_in(mod: str, module: Any, folder: Path) -> bool:
    """Whether `module` was imported from `folder` as an entry of `sys.path`:
    its top-level package or module lies directly in it (a virtual
    environment inside the folder is not)."""
    file = getattr(module, "__file__", None)
    if file is None:
        return False
    try:
        first = Path(file).resolve().relative_to(folder).parts[0]
    except ValueError:
        return False
    top = mod.partition(".")[0]
    return first in (top, f"{top}.py") or first.startswith(f"{top}.")


def _scan(module: ModuleType, out: Discovery) -> None:
    from sverify import ContractedTransform, Node

    for var, value in list(vars(module).items()):
        if isinstance(value, Node):
            out.nodes[var] = value
        elif isinstance(value, ContractedTransform):
            out.transforms[var] = value


def _check_declared(out: Discovery) -> None:
    """Prove each transform the file defines but never applies, and that
    declares its input schemas (`sverify.transform(schemas=)`): its
    `check(schemas)`, recorded as an application. What stops it (a
    refusal) stops the check like an error of the file's own."""
    applied = {id(c.transform) for c in out._collected}
    for t in dict.fromkeys(out.transforms.values()):
        if id(t) in applied or t.schemas is None:
            continue
        try:
            # Keyword-only parameters take no position.
            positional = [
                t.schemas[p]
                for p, v in t.signature.parameters.items()
                if v.kind is inspect.Parameter.POSITIONAL_ONLY
            ]
            named: dict[str, Any] = {
                p: t.schemas[p]
                for p, v in t.signature.parameters.items()
                if v.kind is not inspect.Parameter.POSITIONAL_ONLY
            }
            t.verify(*positional, **named)
        except (Exception, SystemExit) as e:  # noqa: BLE001 - reported, with what was found before it
            out.error = _exited(out.path, e)
            return
