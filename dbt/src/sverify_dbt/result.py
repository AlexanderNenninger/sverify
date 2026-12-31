"""What `check` found, per model, and the files it writes from it."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from sverify.cli import ExitCode

from sverify_dbt.manifest import Hook, Relation, Test, writers_named

#: A test's or constraint's state: `pending` while the check runs.
Status = Literal["pending", "proved", "not_proved", "not_checked"]


@dataclass(kw_only=True)
class TestResult:
    """One of a model's tests or contract constraints."""

    __test__ = False  # not a pytest class

    test: str | None
    """The test's unique id; None for a constraint."""
    name: str | None
    """The test node's name, as selectors know it; None for a constraint."""
    label: str
    """`not_null(order_id)`, `primary_key(customer_id)`."""
    kind: str
    """`"test"` or `"constraint"`."""
    status: Status = "pending"
    """`"proved"`, `"not_proved"` or `"not_checked"` (`"pending"` while
    the check runs)."""
    why: str | None = None
    """Why it is not proved or not checked."""
    counterexample: str | None = None
    """Inputs meeting every test upstream on which the model breaks it."""
    must_run: bool = False
    """Whether `dbt build` must run the test though it is proved: True for a
    test of a model whose built table is not its SELECT's rows alone (an
    incremental model, or another materialization than a table or view), for
    every test of a model that reads such a table, directly or through others,
    whose columns may have older types, for
    every test of a project with a pre-hook or post-hook, for a test
    proved from tests that dbt may not run before it (an unordered
    upstream), for a test whose proof assumes something that dbt
    does not check (`ModelResult.assumed`), and for a test that stores its
    failures (`store_failures`),
    which a skip would leave as the last run wrote them."""
    would_hold: dict[str, list[tuple[str | None, str]]] = field(default_factory=dict)
    """Tests on the inputs under which it would be proved: per input, the
    column and the test's YAML."""
    conditions: list[Any] = field(default_factory=list, repr=False)
    reason: str | None = None
    """sverify's code for why the condition is not proved (`may_be_false`,
    `not_a_key`, ...): the one `sverify explain` takes; `why` is the prose.
    For a test not checked because it is on the model as a whole, the code
    of its kind in `sverify.DATASET_KINDS` (`aggregate_statistic`, ...), on
    which a tool leaves the test to dbt."""

    @property
    def skippable(self) -> bool:
        """Whether `dbt build` may skip the test: it is proved, and nothing
        blocks it."""
        return self.status == "proved" and not self.must_run

    def skip(self, why: str) -> None:
        self.status, self.why = "not_checked", why


def _test_dict(t: TestResult) -> dict[str, Any]:
    """A test as the JSON writes it: what is derived (`skippable`) in place of
    what it comes from (`must_run`), and no conditions."""
    d = {k: v for k, v in asdict(t).items() if k not in ("conditions", "must_run")}
    return d | {"skippable": t.skippable}


@dataclass(kw_only=True)
class NeededTest:
    """A test an input needs before sverify can prove anything of the model:
    a precondition sverify inferred (`Report.needs`)."""

    on: str
    """The input, as `source('app', 'orders')` or `ref('stg_orders')`."""
    column: str | None
    test: str
    """The test to add, as YAML: `dbt_utils.accepted_range: {...}`."""
    why: str | None
    """The runtime error it rules out, and where, in words."""
    condition: str
    """The condition, as SQL."""


@dataclass(kw_only=True)
class ContractIssue:
    """Where the model's result and its contract disagree."""

    column: str
    problem: str


#: The start of a refusal that sverify's reading of the SQL gives.
CANNOT = "sverify cannot check it: "


@dataclass(kw_only=True)
class ModelResult:
    """Everything `check` found about one model."""

    name: str
    unique_id: str
    path: str | None
    ref: str
    refused: str | None = None
    """Why the model was not checked at all: the first of `blockers`."""
    blockers: list[str] = field(default_factory=list)
    """Each reason found why sverify does not read the model. A refusal of a join or of
    another part that is no expression ends the search, so there may be more."""
    cause: str | None = None
    """The unique id of the refused model this one's refusal comes from, through any number
    of models between them; None where the reason is the model's own."""
    enforced: bool = False
    """Whether the model has an enforced contract."""
    tests: list[TestResult] = field(default_factory=list)
    constraints: list[TestResult] = field(default_factory=list)
    """The contract's constraints, when the contract is enforced."""
    contract: list[ContractIssue] | None = None
    """The contract's mismatches (empty: it matches); None without an
    enforced contract."""
    needed: list[NeededTest] = field(default_factory=list)
    may_fail: list[str] = field(default_factory=list)
    """Runtime errors sverify could not rule out."""
    assumed: list[str] = field(default_factory=list)
    """The `SUM`s assumed to fit their type and the double operations
    assumed to stay finite. dbt checks neither, and the engine may give a value
    there: DuckDB's integer `SUM` returns a `HUGEINT` (`duckdb-R6`). So the model's
    proved tests run (`TestResult.must_run`), with a note that names the
    assumption."""
    deterministic: bool = False
    """Two runs on dbt's engine give the same result up to row order, as far as
    sverify proves it: no rows tie in an `ORDER BY` that picks among them, and
    the engine's own profile leaves no option of the model open
    (`Report.meaning`). A sum of doubles leaves the order of its additions open.
    False too where the report has no verdict under that profile."""
    not_assumed: list[str] = field(default_factory=list)
    """Tests on the inputs left out of the preconditions, and why."""
    notes: list[str] = field(default_factory=list)
    sql: str | None = field(default=None, repr=False)
    """The compiled SQL as checked: each input read by its table name."""
    types: dict[str, str] = field(default_factory=dict, repr=False)
    """The column types of the compiled SQL, as its engine names them."""

    def refuse(self, why: str) -> ModelResult:
        self.refused = why
        self.blockers = self.blockers or [why]
        for t in self.tests + self.constraints:
            if t.status == "pending":
                t.skip("the model was refused")
        return self

    def by_status(self, status: Status) -> list[TestResult]:
        return [t for t in self.tests + self.constraints if t.status == status]


@dataclass(kw_only=True)
class CheckResult:
    """The result of `check` for a project."""

    project: str
    root: str
    models: list[ModelResult]
    project_tests: list[TestResult] = field(default_factory=list)
    """The tests on no single model (a singular test reading several),
    listed once for the project: not checked."""
    _tests: dict[str, Test] = field(default_factory=dict, repr=False)
    """The manifest's tests, by unique id."""
    unit_tests: list[str] = field(default_factory=list)
    _relations: dict[str, Relation] = field(default_factory=dict, repr=False)
    """The manifest's models, seeds, snapshots and sources, by unique id."""
    selected: bool = False
    """Whether the check reported on some models only (`check(select=...)`)."""
    adapter: str = "unknown"
    dbt_version: str = "unknown"
    """The dbt-core version that compiled the project."""
    _hooks: list[Hook] = field(default_factory=list, repr=False)
    """The project's pre-hooks, post-hooks and Python models: a proved test is skippable only
    where they all run after it, since one may change a relation after its tests ran."""

    def suggestions(self) -> list[Suggestion]:
        """The tests sverify suggests adding, so that it proves more: what
        each model needs (`Report.needs`), and the tests on the inputs under
        which an unproved test would hold (`Postcondition.needs`).
        One per relation, column and test."""
        out: dict[tuple, Suggestion] = {}

        def add(model: str, ref: str, column: str | None, test: str, why: str) -> None:
            r = self._input(model, ref)
            if r is None:
                return
            key = (r.unique_id, column, test)
            if key in out:
                out[key].why.append(why)
            else:
                out[key] = Suggestion(relation=r, column=column, test=test, why=[why])

        for m in self.models:
            for n in m.needed:
                add(
                    m.unique_id,
                    n.on,
                    n.column,
                    n.test,
                    f"{m.name}: {n.why}" if n.why else f"{m.name} needs it",
                )
            for t in m.tests + m.constraints:
                for ref, tests in t.would_hold.items():
                    for column, test in tests:
                        add(m.unique_id, ref, column, test, f"{m.name}: proves {t.label}")
        return list(out.values())

    def _input(self, model: str, ref: str) -> Relation | None:
        """The relation `ref` writes in `model`, as the model's own inputs name it:
        two packages' models of one name differ by unique id (Q72). A ref no input
        has is the one relation of that text, if there is only one; never a guess."""
        among = self._relations[model].depends_on if model in self._relations else []
        for ids in (among, list(self._relations)):
            found = [r for uid in ids if (r := self._relations.get(uid)) and r.ref == ref]
            if found:
                return found[0] if len({r.unique_id for r in found}) == 1 else None
        return None

    def suggestions_yaml(self) -> str:
        """`suggestions` as a dbt properties file, with each test's reason as
        a comment: merge it into the project's YAML (dbt rejects a second
        entry for a relation another file describes)."""
        suggestions = self.suggestions()
        refused = [m.name for m in self.models if m.refused]
        if suggestions or not refused:
            return suggestions_yaml(
                suggestions, own={m.unique_id.split(".")[1] for m in self.models}
            )
        read = len(self.models) - len(refused)
        what = (
            "every model was refused, so nothing was read"
            if read == 0
            else f"{read} model(s) were read and need none, {len(refused)} refused"
        )
        return (
            f"# sverify-dbt suggests no tests: {what}.\n"
            f"# Refused: {', '.join(refused)}; see the refusals of `check`.\n"
        )

    def __getitem__(self, name: str) -> ModelResult:
        found = [m for m in self.models if name in (m.name, m.unique_id)]
        if len(found) > 1:
            ids = ", ".join(m.unique_id for m in found)
            raise KeyError(f"{name} names several models; use a unique id: {ids}")
        if not found:
            raise KeyError(name)
        return found[0]

    @property
    def proved_tests(self) -> list[TestResult]:
        """The tests proved before any model runs. Not all of them may be
        skipped: an incremental model's incremental runs can still break its
        proved tests. `skippable` and `write_selectors` hold the ones
        `dbt build` may skip (#4270)."""
        return [t for m in self.models for t in m.tests if t.status == "proved"]

    @property
    def skippable(self) -> list[TestResult]:
        """The proved tests `dbt build` may skip (`proved` less those that must run,
        `TestResult.must_run`)."""
        return [t for t in self.proved_tests if not t.must_run]

    @property
    def contract_errors(self) -> list[tuple[str, ContractIssue]]:
        return [(m.name, i) for m in self.models for i in m.contract or []]

    @property
    def refused_contracts(self) -> list[ModelResult]:
        """The models with an enforced contract that sverify refused: their
        contract is not checked, which a gate on contracts must not read as
        met."""
        return [m for m in self.models if m.refused and m.enforced]

    @property
    def unproved_constraints(self) -> list[tuple[str, TestResult]]:
        """The constraints that are not proved or, on a model that was read, not
        checked. A refused model's are not: `refused_contracts` lists it."""
        return [
            (m.name, c)
            for m in self.models
            for c in m.constraints
            if c.status == "not_proved" or (c.status == "not_checked" and not m.refused)
        ]

    def summary(self) -> str:
        tests = [t for m in self.models for t in m.tests] + self.project_tests
        n = {s: sum(t.status == s for t in tests) for s in ("proved", "not_proved", "not_checked")}
        refused = sum(m.refused is not None for m in self.models)
        return (
            f"{len(self.models)} model(s), {refused} refused; {len(tests)} test(s): "
            f"{n['proved']} proved, {n['not_proved']} not proved, {n['not_checked']} not checked"
        )

    def __str__(self) -> str:
        lines: list[str] = []
        for m in self.models:
            lines += _model_lines(m)
            lines.append("")
        if self.project_tests:
            lines.append("tests of several models, not checked:")
            lines += [f"    {t.label}: {t.why}" for t in self.project_tests]
            lines.append("")
        if self.unit_tests:
            lines.append(
                f"{len(self.unit_tests)} unit test(s) not checked: sverify-dbt reads "
                "data tests only"
            )
        if self._hooks:
            lines.append(
                f"{writers_named(self._hooks)}, which may change a relation after its tests ran, "
                "so dbt build keeps the proved tests of each model that one of them may run "
                "before:"
            )
            nodes: dict[tuple[str, str], list[str]] = {}
            for h in self._hooks:
                nodes.setdefault((h.when, _short(h.sql)), []).append(h.node)
            for (when, sql), on in nodes.items():
                where = on[0] if len(on) == 1 else f"{len(on)} nodes, such as {on[0]}"
                lines.append(f"    {where}: {when}" + (f" `{sql}`" if sql else ""))
        lines.append(self.summary())
        return "\n".join(lines)

    def _exit(self, fail_on: str = "contract") -> int:
        """The exit `sverify-dbt check --fail-on fail_on` returns: 1 where
        something is not proved, else 3 where a model is refused and
        `fail_on="refused"` asks, else 0. A refused model's tests are not
        checked, and its reason is the refusal; but a refused model with an
        enforced contract fails the contract gate, since its contract is
        unchecked (#1995)."""
        if fail_on == "never":
            return 0
        failed = bool(self.contract_errors or self.unproved_constraints or self.refused_contracts)
        if fail_on in ("unproved", "refused"):
            failed = (
                failed
                or any(
                    m.by_status("not_proved") or (not m.refused and m.by_status("not_checked"))
                    for m in self.models
                )
                or bool(self.project_tests)
            )  # never checked (#3723)
        if failed:
            return ExitCode.NOT_PROVED.value
        if fail_on == "refused" and any(m.refused for m in self.models):
            return ExitCode.UNSUPPORTED.value
        return 0

    def to_dict(self, exit_code: int | None = None) -> dict[str, Any]:
        """The result as JSON-ready data: the envelope of `sverify check
        --format json` (`cli.schema.json`), with each model as an item and
        the dbt project's own keys beside it. `exit_code` is the exit the
        CLI returns: by default the one `sverify-dbt check` returns, which
        fails on a contract that does not match, a constraint not proved and
        an enforced contract left unchecked (#4270)."""
        from importlib.metadata import version

        from sverify_dbt import formats

        if exit_code is None:
            exit_code = self._exit()
        # Exit 0 says only that the gate passed. The status says what was proved, in the
        # words of the strictest gate's exit (#6325).
        found = exit_code or self._exit("refused")
        status = EXIT_STATUS.get(found, "error")
        if not found and any(map(_promises, self.models)):
            status = "proved"

        items = []
        for m in self.models:
            d = asdict(m)
            d["tests"] = [_test_dict(t) for t in m.tests]
            d["constraints"] = [_test_dict(t) for t in m.constraints]
            d.pop("sql", None)
            items.append(_item(m) | d)
        return {
            "format": 2,
            "sverify": version("sverify"),
            "command": "check",
            "exit": exit_code,
            "status": status,
            "file": self.root,
            "target": None,
            "items": items,
            "findings": formats.findings(self),
            "unchecked": [],
            "error": None,
            "project": self.project,
            "adapter": self.adapter,
            "dbt_version": self.dbt_version,
            "summary": self.summary(),
            "unit_tests": self.unit_tests,
            "hooks": [asdict(h) for h in self._hooks],
            "project_tests": [_test_dict(t) for t in self.project_tests],
        }

    def selector(self, name: str = "sverify_proved") -> dict[str, Any]:
        """A dbt selector that selects the proved tests, for
        `dbt build --exclude selector:<name>`."""
        names = self._selected_fqns()
        definition: dict[str, Any] = (
            {
                "union": [
                    {
                        "intersection": [
                            {"method": "resource_type", "value": "test"},
                            {"method": "fqn", "value": n},
                        ]
                    }
                    for n in names
                ]
            }
            if names
            # dbt has no empty selector: select a test no node is named like,
            # so a model of that name is left in the build (#4530).
            else {
                "intersection": [
                    {"method": "resource_type", "value": "test"},
                    {"method": "fqn", "value": "sverify_dbt_nothing_proved"},
                ]
            }
        )
        return {
            "name": name,
            "description": "Tests sverify-dbt proved from the tests upstream; generated, "
            "do not edit",
            "definition": definition,
        }

    def _selected_fqns(self) -> list[str]:
        """The skippable tests' full fqns, `package.dir.name`, as the
        selector names them (#3722). dbt's `fqn` method matches a value as a
        prefix of a test's fqn, with or without its package, so each is
        qualified and the selector keeps it among tests. A fqn is left to
        dbt when it holds a glob character or when any test it would match,
        its own twin included, is not skippable (#4519)."""
        fqns = {uid: (t.fqn or [t.name]) for uid, t in self._tests.items()}
        skippable = {t.test for t in self.skippable}
        out = set()
        for uid in skippable:
            parts = fqns.get(uid or "")
            if parts is None:
                continue
            fqn = ".".join(parts)
            if any(c in fqn for c in "*?[]"):
                continue
            if all(u in skippable for u, other in fqns.items() if _fqn_selects(fqn, other)):
                out.add(fqn)
        return sorted(out)

    def write_selectors(self, path: str | Path, name: str = "sverify_proved") -> Path:
        """Add (or replace) the selector `name` in a dbt selectors file,
        keeping its other selectors. dbt reads `selectors.yml` at the root
        of the project; then `dbt build --exclude selector:<name>` skips the
        proved tests.

        Raises:
            ValueError: The check reported on some models only: its selector
                would drop the proved tests of the others, so `dbt build`
                would run them again. Write it from a full check."""
        import yaml

        if self.selected:
            raise ValueError(
                "a selector written from some models only drops the proved tests of the "
                "others: write it from a check of the whole project (without --select)"
            )
        path = Path(path)
        data: dict[str, Any] = {}
        if path.is_file():
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        selectors = [s for s in data.get("selectors") or [] if s.get("name") != name]
        selectors.append(self.selector(name))
        data["selectors"] = selectors
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        return path


def _fqn_selects(value: str, fqn: list[str]) -> bool:
    """Whether dbt's `fqn` method with `value` (no glob) selects a node with
    `fqn`: `value` is a prefix of the dotted fqn, with or without the
    package."""
    want = value.split(".")
    for parts in (fqn, fqn[1:]):
        flat = [seg for part in parts for seg in part.split(".")]
        if flat[: len(want)] == want:
            return True
    return False


def _model_lines(m: ModelResult) -> list[str]:
    head = f"{m.name}" + (f" ({m.path})" if m.path else "")
    if m.refused:
        out = [head, f"  refused: {m.refused}"]
        if len(m.blockers) > 1:
            out.append("  and for these reasons:")
            out += [f"    {why.removeprefix(CANNOT)}" for why in m.blockers[1:]]
        if m.constraints:
            out.append("  contract constraints, not checked as the model was refused:")
            out += [f"    {c.label}" for c in m.constraints]
        return out
    out = [head]
    proved = [t for t in m.tests if t.status == "proved" and t.skippable]
    if proved:
        out.append("  proved before the model runs (dbt build may skip them):")
        out += [f"    {t.label}" for t in proved]
    kept = [t for t in m.tests if t.status == "proved" and not t.skippable]
    if kept:
        out.append("  proved of its SELECT, and dbt build still runs them:")
        out += [f"    {t.label}" for t in kept]
    unproved = [t for t in m.tests if t.status == "not_proved"]
    if unproved:
        out.append("  not proved (dbt build still runs them):")
        for t in unproved:
            out += _unproved(t)
    if m.contract is not None:
        if m.contract:
            out.append("  contract does not match:")
            out += [f"    {i.column}: {i.problem}" for i in m.contract]
        else:
            out.append("  contract: columns and types match")
        for c in m.constraints:
            if c.status == "proved":
                out.append(f"    {c.label}: proved")
            elif c.status == "not_proved":
                out += _unproved(c, "not proved, ")
            else:
                out.append(f"    {c.label}: not checked, {c.why}")
    if m.needed:
        out.append("  needs these tests before anything is proved:")
        for n in m.needed:
            where = f"{n.on}, column {n.column}" if n.column else n.on
            out.append(f"    on {where}: {n.test}")
            if n.why:
                out.append(f"      ({n.why})")
    skipped = [t for t in m.tests if t.status == "not_checked"]
    if skipped:
        out.append("  not checked:")
        out += [f"    {t.label}: {t.why}" for t in skipped]
    for e in m.may_fail:
        out.append(f"  may fail at run time: {e}")
    for a in m.assumed:
        out.append(f"  assumes {a} does not overflow (the data must keep it in range)")
    for n in m.notes:
        out.append(f"  note: {n}")
    return out


def _short(sql: str, width: int = 60) -> str:
    """`sql` on one line, cut to `width` characters."""
    one = " ".join(sql.split())
    return one if len(one) <= width else one[: width - 3] + "..."


def _unproved(t: TestResult, status: str = "") -> list[str]:
    out = [f"    {t.label}: {status}{t.why}"]
    if t.counterexample:
        out.append(f"      counterexample: {t.counterexample}")
    for on, tests in t.would_hold.items():
        for col, yaml in tests:
            where = f"{on}, column {col}" if col else on
            out.append(f"      would hold with, on {where}: {yaml}")
    return out


@dataclass(kw_only=True)
class Suggestion:
    """A test to add to a relation (`CheckResult.suggestions`)."""

    relation: Relation
    column: str | None
    """The column it goes on; None for a test on the relation."""
    test: str
    """The test as YAML: `dbt_utils.accepted_range: {arguments: {...}}`."""
    why: list[str]
    """What it lets sverify prove, or which runtime error it rules out, in words."""


def _pasteable(r: Relation, own: set[str] | None) -> bool:
    """Whether a properties entry for `r` goes into this project's YAML as written: an
    unversioned relation of the project itself. A version's column tests interact with
    its `columns` block, and another package's relation is described in that package."""
    return r.version is None and (own is None or r.unique_id.split(".")[1] in own)


def _one_line(text: str) -> str:
    """`text` on one line: a newline in a YAML comment would end it, and what
    follows would be read as YAML (#4530, Q73)."""
    return " ".join(text.split())


def _comment(s: Suggestion) -> list[str]:
    """A suggestion that cannot be pasted, as a comment: the relation with its version
    or package, the column, the test and why, and where it would go."""
    r = s.relation
    package = r.unique_id.split(".")[1]
    where = (
        f"under version {r.version} in the YAML that describes it"
        if r.version is not None
        else f"in the package {package}"
    )
    on = f"column {s.column}" if s.column else "the relation"
    return [
        f"# Not written as YAML: {r.ref} (package {package}), {_one_line(on)}, {_one_line(s.test)}",
        f"#   it would go {where}.",
        *[f"#   {_one_line(why)}" for why in s.why],
    ]


def suggestions_yaml(suggestions: list[Suggestion], own: set[str] | None = None) -> str:
    """Suggestions as dbt YAML, grouped by relation and column. `own` is the packages
    whose YAML the project holds (default: all): the others' suggestions, and a
    versioned model's, are comments that say where each would go."""
    if not suggestions:
        return "# sverify-dbt suggests no tests: nothing more is provable by adding one\n"
    comments = [c for s in suggestions if not _pasteable(s.relation, own) for c in _comment(s)]
    suggestions = [s for s in suggestions if _pasteable(s.relation, own)]
    if not suggestions:
        return "\n".join(comments) + "\n"
    groups: dict[str, dict[str, Any]] = {}
    for s in suggestions:
        r = s.relation
        g = groups.setdefault(r.unique_id, {"rel": r, "cols": {}})
        g["cols"].setdefault(s.column, []).append(s)
    lines = [
        "# Tests sverify-dbt suggests (sverify-dbt suggest): merge them into the",
        "# YAML that describes each relation.",
        "version: 2",
    ]
    sections = {"sources": [], "models": [], "seeds": [], "snapshots": []}
    for g in groups.values():
        r = g["rel"]
        kind = "sources" if r.resource_type == "source" else r.resource_type + "s"
        sections[kind].append(g)
    for kind, gs in sections.items():
        if not gs:
            continue
        lines.append(f"{kind}:")
        if kind == "sources":
            by_source: dict[str, list] = {}
            for g in gs:
                by_source.setdefault(g["rel"].source_name, []).append(g)
            for name, tables in by_source.items():
                lines += [f"  - name: {_scalar(name)}", "    tables:"]
                for g in tables:
                    lines += _relation_lines(g, "      ")
        else:
            for g in gs:
                lines += _relation_lines(g, "  ")
    return "\n".join(lines + comments) + "\n"


def _scalar(text: str) -> str:
    """A name as one YAML scalar: plain when it reads back as the same string
    (`orders`), quoted when it would not (`on`, `1e3`, `a: b`, `#x`) (Q73)."""
    import yaml

    return yaml.safe_dump(text, width=10**9).split("\n...")[0].strip()


def _relation_lines(g: dict[str, Any], pad: str) -> list[str]:
    lines = [f"{pad}- name: {_scalar(g['rel'].name)}"]
    table = g["cols"].pop(None, [])
    if table:
        lines.append(f"{pad}  data_tests:")
        lines += _test_lines(table, pad + "    ")
    if g["cols"]:
        lines.append(f"{pad}  columns:")
        for col, tests in g["cols"].items():
            lines += [f"{pad}    - name: {_scalar(col)}", f"{pad}      data_tests:"]
            lines += _test_lines(tests, pad + "        ")
    return lines


def _test_lines(tests: list[Suggestion], pad: str) -> list[str]:
    out = []
    for s in tests:
        out += [f"{pad}# {_one_line(why)}" for why in s.why]
        out.append(f"{pad}- {s.test}")
    return out


#: `status` of the JSON envelope by exit code, as `sverify check` words them.
EXIT_STATUS = {c.value: c.status for c in ExitCode}


def _promises(m: ModelResult) -> bool:
    """Whether `m` has anything to prove: a test, a constraint or an enforced contract."""
    return bool(m.tests or m.constraints or m.contract is not None)


def _item(m: ModelResult) -> dict[str, Any]:
    """A model as an item of `cli.schema.json`: `proved` when every test and
    constraint is, `ok` when it was read and has none and no enforced contract, `refused`
    when sverify cannot read it, else `not_proved`."""
    rest = [t for t in m.tests + m.constraints if t.status != "proved"]
    if m.refused:
        status = "refused"
    elif rest or m.contract:
        status = "not_proved"
    else:
        status = "proved" if _promises(m) else "ok"
    return {
        "name": m.name,
        "nodes": [m.name],
        "status": status,
        "summary": {
            "guarantees": [t.label for t in m.tests + m.constraints if t.status == "proved"],
            "checks": [],
            "not_proved": [f"{t.label}: {t.why}" if t.why else t.label for t in rest]
            + [f"{i.column}: {i.problem}" for i in m.contract or []],
        },
        "links": [],
        "report": None,
    }
