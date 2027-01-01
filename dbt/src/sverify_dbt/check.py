"""Check a compiled dbt project with sverify: each model's tests and
contract, proved from the tests on what it reads.

Each model is checked on its own, as dbt builds it: its compiled SQL is
`sv.verify`'s transformation over its inputs (its `ref`s and `source`s), the
tests on those inputs are `requires`, and its own tests and contract
constraints are `ensures`. Under `dbt build` a failing test with severity
error skips every model downstream, so a model's inputs meet their tests
whenever it runs: they are its preconditions, proved or not.
"""

from __future__ import annotations

import dataclasses
import re
import warnings
from collections import Counter
from collections.abc import Callable, Container, Iterable, Sequence
from pathlib import Path
from typing import Any

import sqlglot as sg
from sqlglot.optimizer.scope import Scope, traverse_scope
from sverify import label, references
from sverify.errors import ConditionError, ConditionTypeError, UnsupportedError

from sverify_dbt import adapters, mapping
from sverify_dbt.adapters import first_line as _first_line
from sverify_dbt.blockers import blockers
from sverify_dbt.manifest import Column, Hook, Project, Relation, Test, load, writers_named
from sverify_dbt.result import (
    CANNOT,
    CheckResult,
    ContractIssue,
    ModelResult,
    NeededTest,
    TestResult,
)


def check(
    project: str | Path | Project,
    *,
    target_path: str | Path | None = None,
    select: Iterable[str] | None = None,
    counterexamples: int = 200,
) -> CheckResult:
    """Check the tests and contracts of a dbt project after `dbt compile`.

    Args:
        project: The dbt project's directory, or a `Project` already loaded.
        target_path: The project's target directory, relative to it
            (default `target`). Not with a loaded `Project`, which has its own.
        select: Model names to report on (all by default). Their upstream
            models are checked too, since their tests are the inputs'.
        counterexamples: How many small inputs sverify tries for each
            unproved test; 0 skips the search.

    Returns:
        A `CheckResult`: per model, the tests proved, not proved and not
        checked, the contract, and the source tests it needs.

    Raises:
        sverify_dbt.ProjectError: No manifest, or no installed sverify
            profile reads the project's adapter.
        ValueError: `counterexamples` is negative, or `target_path` comes with a
            loaded `Project`.
    """
    if counterexamples < 0:
        raise ValueError(f"counterexamples must be 0 or more, not {counterexamples}")
    if isinstance(project, Project):
        if target_path is not None:
            raise ValueError("target_path belongs to sverify_dbt.load: pass it there")
        proj = project
    else:
        proj = load(project, "target" if target_path is None else target_path)
    return _Checker(proj, counterexamples).run(set(select) if select else None)


#: The bounds of the search for input tests that prove a model test
#: (`_blame_nulls`): at most this many uncovered input columns, and this many
#: extra checker calls per model.
_BLAME_COLUMNS = 12
_BLAME_CALLS = 24

#: What `sv.verify` raises for a condition it cannot take: a refusal, a value it
#: rejects, or types that do not compare (`ConditionTypeError`, #4530, #4945).
_REJECTED = (UnsupportedError, ValueError, ConditionTypeError)
#: A condition `sv.verify` rejects as written, which may be an input's (#3159).
_AS_WRITTEN = (ValueError, ConditionTypeError)


def _hooked(hooks: list[Hook]) -> str:
    """Why `hooks` keep a model's proved tests in `dbt build` (rulings 437 and 652)."""
    return (
        f"the project has {writers_named(hooks)} (listed at the end), and dbt may run one after "
        "this model's inputs are tested: it may change them, so dbt build keeps running its "
        "tests. One on a model that reads this one, directly or through others, runs later and "
        "doesn't count"
    )


def _in_names(names: Iterable[str], columns: Iterable[str]) -> tuple[str, ...]:
    """`names` as the table has its columns: DuckDB and Spark read a name in any case."""
    have = {k.lower(): k for k in columns}
    return tuple(have.get(n.lower(), n) for n in names)


def _recase(c: Any, columns: Iterable[str]) -> Any:
    """A key condition (`sv.unique`, `sv.key`) with its columns named as the table has
    them, which `sv.verify` looks up as written (#4530, Q45)."""
    if dataclasses.is_dataclass(c) and isinstance(getattr(c, "cols", None), tuple):
        return dataclasses.replace(c, cols=_in_names(c.cols, columns))  # type: ignore[arg-type]
    return c


class _Checker:
    def __init__(self, project: Project, counterexamples: int):
        self.p = project
        self.tests_by = project.tests_by_relation()
        """The tests by relation, as `project.tests` holds them at the start of
        the check."""
        self.counterexamples = counterexamples
        self._not_nulls: dict[str, set[str]] = {}
        self.engine = adapters.engine(project.adapter)
        self.names = _input_names(project.relations.values(), self.engine.name, self.engine.dialect)
        self.by_input = {n: uid for uid, n in self.names.items()}
        """The relation of each input table name (`names` inverted)."""
        self.dialect = self.engine.dialect
        self.results: dict[str, ModelResult] = {}
        self.proved: set[str] = set()
        """Unique ids of the tests proved of the built table so far, upstream
        first: proved, and skippable (`_settle`)."""
        self.select_only: set[str] = set()
        """Unique ids of the tests proved of a model's SELECT only, not of
        the table dbt builds from it (an incremental run), or proved where a
        hook may run before the test."""
        self.unchecked: set[str] = set()
        """Unique ids of the tests whose proof assumes something that dbt does not
        check (`Postcondition.without_assumed`): they run (`_unchecked`)."""
        self.created: dict[str, str | None] = {}
        """Per relation, None once it is a table or view of the scratch
        database, else why not."""
        self.incomplete: dict[str, dict[str, str]] = {}
        """Per relation, its columns whose type the project states without the digits
        sverify needs (`NUMBER`), each with that type."""
        self.precision: dict[str, dict[str, str]] = {}
        """Per source, the timestamp columns read at the precision its YAML states, each with
        that type: nothing else says that they hold no finer digits (F684)."""
        self.written: dict[tuple[str, str], str] = {}
        """The name of such a column, by its source and the engine's name, as SQL writes it."""
        self.too_fine: dict[str, dict[str, tuple[str, str]]] = {}
        """Per source, the timestamp columns whose type in catalog.json is finer than the one
        its YAML states: the catalog's type and the YAML's."""
        self.converted: dict[str, str] = {}
        """Per model, why its contract's table may hold other values than its SELECT."""
        self.older: dict[str, list[Relation]] = {}
        """Per model whose readers may meet other column types than `_ensure_relation`
        gives them, the relations dbt does not make anew that they come from (`_mark`), and
        the refused models among them (`_stated_types`)."""
        self.stated: dict[str, tuple[str, str]] = {}
        """Per refused model whose readers are checked over types that dbt does not enforce,
        where the project states them, and what would make dbt enforce them."""
        self.settings = _changed_settings(project, self.engine)
        """Why no model is read: a hook changes a setting the reading assumes."""
        self.file_typed: set[str] = set()
        """The sources whose column types were read from their files."""
        self.by_name = {
            _parts(sg.exp.to_table(r.relation_name, dialect=self.dialect), self.engine.name): r
            for r in project.relations.values()
            if r.relation_name and r.resource_type == "source"
        }
        """Sources by the parts of their relation name."""
        self.writers = _writers(project.relations.values(), self.dialect)
        """Per source over a table the project itself builds, the relation that writes it."""
        self.file_writers = [
            r
            for r in project.relations.values()
            if r.resource_type != "source"
            and (
                self.engine.writes_files(r)
                or (r.materialized or "view") in project.materializations
            )
        ]
        """The nodes that write, or may write, files a source can read."""
        self.before_hook = {
            h.node: self._upstream({h.node}) - {h.node} if h.node in project.relations else set()
            for h in project.hooks
        }
        """Per node with a hook, the relations strictly upstream of it. dbt runs the hook after
        them and after their tests (`_hooks_beside`). None are for a test's own hook: dbt puts
        no test after another one."""

    def _hooks_beside(self, uids: Iterable[str]) -> list[Hook]:
        """The hooks that may run before a test over `uids`, or before a model it reads: all
        but those on a node strictly downstream of every one of `uids` (ruling 437, H2).
        dbt-core 1.12.6 starts such a node only after each test whose relations are all
        upstream of it: `Compiler.add_test_edges` (dbt/compilation.py)."""
        read = set(uids)
        return [h for h in self.p.hooks if not read <= self.before_hook[h.node]]

    def run(self, select: set[str] | None) -> CheckResult:
        models = self.p.models
        if select:
            wanted = {m.unique_id for m in models if m.name in select}
            unknown = select - {m.name for m in models}
            if unknown:
                raise ValueError(f"no model named {', '.join(sorted(unknown))}")
            wanted = self._upstream(wanted)
            models = [m for m in models if m.unique_id in wanted]
        for m in models:
            self.results[m.unique_id] = self._model(m)
        shown = [r for r in self.results.values() if not select or r.name in select]
        return CheckResult(
            project=self.p.name,
            root=str(self.p.root),
            models=shown,
            project_tests=self._project_tests({r.unique_id for r in shown}, bool(select)),
            _tests=self.p.tests,
            unit_tests=self.p.unit_tests,
            _relations=self.p.relations,
            selected=bool(select),
            adapter=self.p.adapter,
            dbt_version=self.p.dbt_version,
            _hooks=self.p.hooks,
        )

    def _project_tests(self, shown: set[str], selected: bool) -> list[TestResult]:
        """The tests on no single model that read a shown model: a singular
        test reading several (a reconciliation), not checked (#3723). A
        whole-project check lists those that read no model too, sources only
        or nothing (#4530)."""
        out = []
        for t in self.p.tests.values():
            on = self.p.relations.get(t.on) if t.on else None
            if on is not None and (on.is_model or t.kind is not None):
                continue  # listed with the model it is on, or a source's own test
            reads_model = any(
                (r := self.p.relations.get(d)) is not None and r.is_model for d in t.depends_on
            )
            if shown.intersection(t.depends_on) or (not selected and not reads_model):
                tr = TestResult(test=t.unique_id, name=t.name, label=t.name, kind="test")
                tr.skip(
                    "a singular test: sverify-dbt reads generic tests only"
                    if t.kind is None
                    else "it is on no single model: sverify-dbt reads a test on one model"
                )
                out.append(tr)
        return out

    def _upstream(self, uids: set[str]) -> set[str]:
        out = set(uids)
        todo = list(uids)
        while todo:
            for d in self.p.relations[todo.pop()].depends_on:
                if d not in out and d in self.p.relations:
                    out.add(d)
                    todo.append(d)
        return out

    # ---- inputs -------------------------------------------------------------

    def _inputs(self, m: Relation) -> list[Relation]:
        """The relations `m`'s compiled SQL reads: its dependencies, with each
        ephemeral model replaced by what it reads, transitively. dbt inlines an
        ephemeral model into its consumer as a CTE, so the consumer's SQL names
        the ephemeral's inputs and never the ephemeral model."""
        out: dict[str, Relation] = {}

        def add(unique_id: str) -> None:
            r = self.p.relations.get(unique_id)
            if r is None or unique_id in out:
                return
            if r.is_model and r.materialized == "ephemeral":
                for d in r.depends_on:
                    add(d)
            else:
                out[unique_id] = r

        for d in m.depends_on:
            add(d)
        return list(out.values())

    def _read_by_name(self, tree: sg.exp.Expr, inputs: list[Relation]) -> list[Relation]:
        """The sources `sql` reads by their relation name without `source()`,
        as a package macro writes them (Fivetran's `union_data`, #3170). dbt
        builds no source, so its tests hold of the table read, and it is an
        input like the others. A model, seed or snapshot read so stays
        refused: dbt builds those in order, and without `ref()` the model may
        read one before its refresh while its tests check the new table. A
        name no relation has (a view a macro points at) stays refused too."""
        # A name an input already has is that input, whichever relation
        # `by_name` holds for it.
        have = {
            _parts(sg.exp.to_table(r.relation_name, dialect=self.dialect), self.engine.name)
            for r in inputs
            if r.relation_name
        }
        out: dict[str, Relation] = {}
        for t in tree.find_all(sg.exp.Table):
            if not isinstance(t.this, sg.exp.Identifier):
                continue
            parts = _parts(t, self.engine.name)
            if parts in have:
                continue
            r = self.by_name.get(parts)
            if r is not None:
                out[r.unique_id] = r
        return list(out.values())

    def _ensure_relation(self, r: Relation) -> str | None:
        """Make `r` an input table of the engine, with the project's column
        types (a model's, those the engine gave its SQL); None when done,
        else why it cannot be.

        A model is a table and no view: DuckDB inlines a view into every
        query that reads it, so a project whose models read a model twice
        grows the bound plan exponentially with its depth (tuva's 150-model
        chunks went past 10 GB, #3169). Only the columns are read, never
        the rows, so a table of the same types serves."""
        if r.unique_id in self.created:
            return self.created[r.unique_id]
        why: str | None = None
        name = self.names[r.unique_id]
        if r.is_model:
            res = self.results.get(r.unique_id)
            if res is None or res.sql is None:
                types = self._stated_types(r)
                failure = f"{self.engine.title} does not know the column types of {r.ref}"
                if types is None or (why := self.engine.create(name, types, failure)):
                    why = self._not_read(r, res, why)
            else:
                types = self.engine.built(res.sql, res.types, self._cast_to(r, res))
                why = self.engine.create(name, types, f"{self.engine.title} cannot plan {r.ref}")
        else:
            types = self._declared(r)
            if types is None and r.external:
                types, why = self.engine.file_types(r, self.p.root)
                if types is not None:
                    self.file_typed.add(r.unique_id)
            if types is None and r.resource_type == "snapshot":
                why = (
                    f"{r.ref} is a snapshot, whose columns include some dbt adds and no YAML "
                    "lists (dbt_scd_id, dbt_updated_at, dbt_valid_from, dbt_valid_to, under "
                    "the names its config gives): run `dbt snapshot` and then `dbt docs "
                    "generate`, so that target/catalog.json has the columns of the loaded table"
                )
            elif types is None:
                untyped = r.untyped()
                some = untyped and any(c.data_type for c in r.columns.values())
                what = f"no column type for {', '.join(untyped)}" if some else "no column types"
                why = why or (
                    f"{r.ref} has {what}: give each of its columns a data_type in "
                    "its YAML, or run `dbt seed` (for a seed) and then `dbt docs generate`, so "
                    "that target/catalog.json has the types of the loaded table"
                )
            else:
                why = self.engine.create(
                    name, types, f"{self.engine.title} does not know the column types of {r.ref}"
                )
        self.created[r.unique_id] = why
        return why

    def _stated_types(self, r: Relation) -> dict[str, str] | None:
        """The column types the project states of the refused model `r`, over which its
        readers are checked as over a source; None where it states none, and for an ephemeral
        model, of which dbt builds no table. dbt creates a table with the types of its enforced
        contract. Nothing holds the table to the types of the catalog or of the YAML alone, so
        the readers' tests run (`_mark`, ruling 640)."""
        if r.materialized == "ephemeral":
            return None
        ends = f"An enforced contract on {r.ref}, materialized as a table, removes this"
        if r.contract and r.materialized == "table" and r.language == "sql":
            full = {self._name(c): c.data_type for c in r.columns.values()}
            types = {c: t for c, t in full.items() if t and not self.engine.incomplete(t)}
            if not self._contract_table(r):
                ends = (
                    f"The contract of {r.ref} doesn't remove this, as "
                    f"`{self.p.materializations['table']}` overrides its materialization"
                )
            elif len(types) < len(full):
                lack = ", ".join(c for c in full if c not in types)
                ends = (
                    f"The contract of {r.ref} removes this once its YAML gives the full type of "
                    f"{lack}, a number's with its precision and scale"
                )
            elif types and self.engine.creates_contract:
                return types
        stated = self._declared(r)
        if stated is not None:
            self.older[r.unique_id] = [r]
            listed = r.catalog and stated.keys() <= r.catalog.keys()
            self.stated[r.unique_id] = ("target/catalog.json" if listed else "its YAML", ends)
        return stated

    def _not_read(self, r: Relation, res: ModelResult | None, why: str | None) -> str:
        """Why no model can read the refused model `r`, whose stated types the engine does not
        take (`why`) or are missing: with the reason of the model where the refusals start."""
        text = f"{r.ref} could not be read"
        if res is not None and res.refused:
            root = self.results[res.cause] if res.cause else res
            text += "" if root is res else f", as it depends on {root.ref}"
            text += f" ({root.refused})"
        if r.materialized == "ephemeral":
            return text
        if why:
            return f"{text}, and {why}"
        return (
            f"{text}, and the project does not state its column types. To check the models that "
            "read it, give each of its columns a data_type in its YAML, or run `dbt docs "
            "generate` once it is built"
        )

    def _declared(self, r: Relation) -> dict[str, str] | None:
        """The column types the project states of `r`, by the engine's column names. A type
        catalog.json gives without its digits (`NUMBER`) states no scale, so the YAML's
        stands for it, where that is complete. A seed that each build makes anew has the
        types of its `column_types`, whatever table the catalog describes. A source's
        timestamp, or a refused model's, is read at the YAML's precision where the catalog
        gives none (F684)."""
        if r.resource_type == "seed" and self._made_anew(r):
            r = dataclasses.replace(r, catalog=None)
        types = r.declared_types()
        if types is None:
            return None
        yaml = {c.name.lower(): c for c in r.columns.values()}
        out = {}
        for c, t in types.items():
            col = r.columns.get(c) or yaml.get(c.lower())
            if c not in (r.catalog or {}):  # the YAML's name, or a CSV header's
                c = self.engine.name(c, quoted=col is not None and col.quoted)
            out[c] = self.engine.complete(t, col.data_type if col else None)
            if r.resource_type in ("source", "model") and col is not None and col.data_type:
                out[c] = self._at_precision(r, c, out[c], col)
        self.incomplete[r.unique_id] = {c: t for c, t in out.items() if self.engine.incomplete(t)}
        return out

    def _at_precision(self, r: Relation, c: str, t: str, col: Column) -> str:
        """The type of the column `c` of the source `r`, `col` in its YAML: `t`, the catalog's
        or the YAML's own, or the YAML's where that states six digits or fewer of a timestamp
        whose precision the catalog leaves out."""
        declared = col.data_type or ""
        digits = self.engine.precision(declared)
        if digits is None or digits > 6:
            return t
        listed = self.engine.precision(t)
        if listed is not None and listed > digits:
            self.too_fine.setdefault(r.unique_id, {})[c] = (t, declared)
        if self.engine.listed_bare(t) or t == declared:
            self.precision.setdefault(r.unique_id, {})[c] = declared
            self.written[r.unique_id, c] = mapping.ident(c) if col.quoted else col.name
            return declared
        return t

    def _rests_on_precision(self, inputs: list[Relation], tree: Any) -> list[str]:
        """A note on each source of `inputs` whose timestamps the model reads at the YAML's
        precision, with the test that checks it: the proofs are wrong where such a column
        holds finer digits (F684). None on a column that has the test."""
        notes = []
        for r in inputs:
            columns = _used(tree, self.precision.get(r.unique_id, {}), self.engine.name)
            tested = [
                c
                for t in self.tests_by.get(r.unique_id, [])
                if t.blocks
                if (c := self._precision_tested(t))
            ]
            for c in columns:
                if c in tested:
                    continue
                name = self.written[r.unique_id, c]
                notes.append(
                    f"it assumes that {name} of {r.ref} has no digits finer than a microsecond, "
                    f"as its YAML says ({self.precision[r.unique_id][c]}). If it has, a proof "
                    "that compares, joins or groups on it is wrong. This test on the column "
                    f"checks it: {_precision_test(name)}"
                )
        return notes

    def _precision_tested(self, t: Test) -> str | None:
        """The column of a source whose precision the test `t` checks, as `_precision_test`
        writes it; None for another test."""
        if t.kind != "dbt_utils.expression_is_true" or t.where is not None or t.on is None:
            return None
        written = _squeezed(str(t.kwargs.get("expression", "")))
        for c in self.precision.get(t.on, {}):
            name = self.written[t.on, c]
            if (t.column or "").strip('"').lower() == name.strip('"').lower() and (
                written == _squeezed(_precision_condition(name))
            ):
                return c
        return None

    def _finer(self, inputs: list[Relation], tree: Any) -> str | None:
        """Why a model isn't checked that uses a source's timestamp whose precision is finer
        in catalog.json than in the YAML."""
        for r in inputs:
            finer = self.too_fine.get(r.unique_id, {})
            if used := _used(tree, finer, self.engine.name):
                listed = ", ".join(
                    f"{c} is {finer[c][0]} in target/catalog.json and {finer[c][1]} in its YAML"
                    for c in used
                )
                return (
                    f"sverify cannot check it: of {r.ref}, {listed}. The table may hold "
                    "finer digits than the YAML says; write the table's type in the YAML"
                )
        return None

    def _cast_to(self, m: Relation, res: ModelResult) -> dict[str, str | None] | None:
        """The types of an enforced contract dbt creates `m`'s table with, by the model's
        columns; None where it creates none so (a view has its SELECT's types). An
        incremental model's table may be older than its contract: `_mark` keeps its
        readers' tests in the build (#6481)."""
        if not m.contract or m.materialized not in ("table", "incremental"):
            return None
        declared = {self._name(c): c.data_type for c in m.columns.values()}
        return {c: declared.get(c) for c in res.types}

    def _spelled(self, names: Sequence[str], m: Relation) -> list[str]:
        """The model's result columns `names` as its YAML writes them, where it does."""
        written = {self._name(c): c.name for c in m.columns.values()}
        return [written.get(n, n) for n in names]

    def _name(self, c: Column) -> str:
        """The name the engine gives the column `c` of a YAML."""
        return self.engine.name(c.name, quoted=c.quoted)

    def _blockers(self, sql: str, inputs: list[Relation], e: BaseException) -> list[str]:
        """The reasons sverify can't read `sql`, which it refused with `e`, the first."""
        found: list[Any] = [e]
        if isinstance(e, UnsupportedError):
            tables = self.engine.ibis_tables([self.names[r.unique_id] for r in inputs])
            found = blockers(e, sql, tables, self.dialect, self.engine.read)
        whys = [self._digits_wanted(inputs, b) or _refusal(b, self.engine) for b in found]
        return list(dict.fromkeys(whys))

    def _digits_wanted(self, inputs: list[Relation], e: Exception) -> str | None:
        """The refusal of a model that uses a column whose type lacks its digits: it lists
        every such column of the table, so that the user can write them at once. None where
        `e`, the front-end's refusal, is about something else."""
        if getattr(e, "construct", None) != "COLUMN":
            return None
        for r in inputs:
            missing = self.incomplete.get(r.unique_id) or {}
            if used := [c for c in missing if f"the column {c} of " in str(e)]:
                listed = ", ".join(f"{c} ({t})" for c, t in missing.items())
                return (
                    f"sverify cannot check it: it uses {', '.join(used)} of {r.ref}, whose type "
                    "is given without precision and scale; write the full type in its YAML, such "
                    "as `data_type: number(12,2)`, also where catalog.json lists the column. "
                    f"Columns of {r.ref} without them: {listed}"
                )
        return None

    def _not_null(self, r: Relation) -> set[str]:
        """The columns of `r` its tests or contract keep from being NULL. Its
        readers come after it, when its own tests are settled, so each
        relation's is worked out once and shared, never changed."""
        if (got := self._not_nulls.get(r.unique_id)) is None:
            got = self._not_nulls[r.unique_id] = self._read_not_null(r)
        return got

    def _read_not_null(self, r: Relation) -> set[str]:
        out = set()
        for t in self.tests_by.get(r.unique_id, []):
            if self._holds(t):
                out |= mapping.not_null_columns(t)
        if self._contract_table(r):
            # The table's DDL enforces them (a view's DDL, an incremental
            # model's older table, and whatever an override builds, may not).
            kinds = self.engine.contract_stops_null
            for c in r.columns.values():
                if any(k.get("type") in kinds for k in c.constraints):
                    out.add(c.name)
            # dbt leaves a `not_null` stated on the model out of the DDL, on every adapter.
            for k in r.constraints:
                if k.get("type") in kinds - {"not_null"}:
                    out.update(k.get("columns") or [])
        kept = self._constraint_conditions(r)
        out |= {c for c in r.columns if f"{mapping.ident(c)} IS NOT NULL" in kept}
        return out

    def _constraint_conditions(self, r: Relation) -> list:
        """The conditions of `r`'s contract constraints that hold of the
        relation downstream: proved of its SELECT, which is the built relation
        only for a table or view that every hook and Python model runs after. An
        incremental run appends to a table its SELECT's proof does not cover, and a hook
        may change it (#4518). One whose proof assumes something dbt does not check is left out:
        unlike a test, a constraint does not run (ruling 631)."""
        res = self.results.get(r.unique_id)
        if not (r.is_model and r.contract and res) or self._not_the_select(r):
            return []
        if self._hooks_beside([r.unique_id]):
            return []
        return [
            k
            for c in res.constraints
            if c.status == "proved" and not c.must_run
            for k in c.conditions
        ]

    def _ephemeral_parents(self, t: Test) -> list[str]:
        """The ephemeral models a foreign key refers to: they have no table."""
        return [
            r.ref
            for d in t.depends_on
            if d != t.on and (r := self.p.relations.get(d)) and r.materialized == "ephemeral"
        ]

    def _holds(self, t: Test) -> bool:
        """The test holds when the model downstream runs: `dbt build` stops
        on its failure, or it is proved. A test with thresholds never blocks,
        so it holds only by its proof, and is assumed as its strict condition
        (`side="requires"`), never as the threshold (ruling 392)."""
        return t.blocks or t.unique_id in self.proved

    def _requires(self, inputs: list[Relation]) -> tuple[dict, list[str]]:
        """The preconditions per input table, and what was left out."""
        out: dict[str, list] = {}
        skipped: list[str] = []

        read = {r.unique_id for r in inputs}  # an ephemeral model's inputs too

        def table_of(uid: str) -> str | None:
            return self.names[uid] if uid in read else None

        for r in inputs:
            name = self.names[r.unique_id]
            conds: list = []
            nn = self._not_null(r)
            held = [t for t in self.tests_by.get(r.unique_id, []) if self._holds(t)]
            for t in self.tests_by.get(r.unique_id, []):
                if not self._holds(t):
                    sev = t.severity.lower()
                    why = (
                        "proved under an assumption that dbt does not check"
                        if t.unique_id in self.unchecked
                        else "proved of its SELECT only, not of the built table"
                        if t.unique_id in self.select_only
                        else "not proved"
                    )
                    skipped.append(f"{r.ref}: {t.short} (severity {sev}, {why})")
                    continue
                if self._precision_tested(t):  # what the column's type says (F684)
                    continue
                got = mapping.test_conditions(
                    t, side="requires", table_of=table_of, not_null=nn, siblings=held
                )
                if got.conditions:
                    if why := self._refuses(got.conditions, self.engine.columns(name)):
                        skipped.append(f"{r.ref}: {t.short}: {why}")
                        continue
                    conds += [self._in_case(c, name) for c in got.conditions]
                elif t.kind in ("relationships", "dbt_constraints.foreign_key") and (
                    eph := self._ephemeral_parents(t)
                ):
                    skipped.append(
                        f"{r.ref}: {t.short}: its parent {', '.join(eph)} is ephemeral, which "
                        "dbt inlines: no table of it to refer to (#4530)"
                    )
                elif got.reason and got.reason != mapping.NOT_READ:
                    skipped.append(f"{r.ref}: {t.short}: {got.reason}")
            conds += self._constraint_conditions(r)
            out[name] = conds
        return out, skipped

    def _no_such_name(self, t: Test, columns: Iterable[str]) -> str | None:
        """Why the engine finds no column by a name `t` writes: Snowflake keeps `"id"` and
        `ID` apart, and the test's query fails on the one the model doesn't have."""
        if not self.engine.upper:
            return None
        have = {c.upper(): c for c in columns}
        try:
            names = sorted(mapping.names_written(t))
        except sg.errors.SqlglotError as e:
            return f"sverify cannot read its names: {e}"
        for text, quoted in names:
            name = self.engine.name(text, quoted=quoted)
            if (own := have.get(name.upper(), name)) != name:
                why = (
                    f"the test has the name in quotes, so write {own} there"
                    if quoted
                    else "`quote: true`, or `quote_columns: true` in a test of several columns, "
                    "keeps a column's name as it is written"
                )
                return (
                    f"it reads the column {name}, and the model has {own}, another name in "
                    f"{self.engine.title}: {why}"
                )
        return None

    def _refuses(self, conditions: list, columns: dict[str, str]) -> str | None:
        """Why the engine may read one of a test's `conditions` otherwise than sverify."""
        why = next((w for c in conditions if (w := self.engine.refuses(c, columns))), None)
        return why and f"sverify does not read it as {self.engine.title}'s SQL: {why}"

    def _in_case(self, c: Any, own: str) -> Any:
        """A foreign key of the table `own` with its columns, and the referenced
        table's, named as the tables have them: DuckDB and Spark read a name in
        any case, but `sv.references` looks it up as written (#4530, Q46)."""

        def named(table: str, names: tuple[str, ...]) -> tuple[str, ...]:
            return _in_names(names, self.engine.columns(table))

        if not (hasattr(c, "others") and hasattr(c, "table")):  # not `sv.references`
            return _recase(c, self.engine.columns(own))
        others = named(c.table, c.others)
        return references(
            *named(own, c.cols), to=(c.table, others[0] if len(others) == 1 else list(others))
        )

    # ---- one model ----------------------------------------------------------

    def _model(self, m: Relation) -> ModelResult:
        res = ModelResult(
            name=m.name,
            unique_id=m.unique_id,
            path=m.path,
            ref=m.ref,
            enforced=bool(m.contract),
        )
        if m.materialized == "ephemeral":
            readers = sorted(r.name for r in self.p.models if m.unique_id in r.depends_on)
            res.notes.append(
                "ephemeral: dbt inlines it into "
                + (", ".join(readers) if readers else "no model")
                + "; it is checked there, and sverify-dbt leaves the tests on it to dbt"
            )
            for t in self.tests_by.get(m.unique_id, []):
                tr = TestResult(test=t.unique_id, name=t.name, label=t.short, kind="test")
                tr.skip("a test on an ephemeral model is left to dbt")
                res.tests.append(tr)
            if m.contract:
                # dbt builds no relation for it, so no contract holds of one;
                # a gate on contracts must not read it as met (#4530).
                res.refuse(
                    "an ephemeral model: dbt builds no table for it, so its contract is not "
                    "enforced and sverify does not check it"
                )
            return res
        if m.language != "sql":
            return self._refuse(
                res,
                m,
                f"a {m.language} model: sverify reads SQL models only; dbt still runs its tests",
            )
        if not m.compiled_code:
            return self._refuse(
                res,
                m,
                "no compiled SQL in the manifest: run `dbt compile` (or `dbt build`) first; "
                "`dbt parse`, `dbt ls` and a `dbt test` without the model leave it out",
            )
        if self.settings:
            return self._refuse(res, m, self.settings)
        try:
            tree = _parse(m.compiled_code, self.dialect)
        except _Unreadable as e:
            return self._refuse(res, m, str(e))
        inputs = self._inputs(m)
        unordered = self._read_by_name(tree, inputs)
        inputs += unordered
        unread = []
        for r in inputs:
            why = self._ensure_relation(r)
            if why:
                unread.append(why)
                parent = self.results.get(r.unique_id)
                if res.cause is None and parent is not None and parent.refused:
                    res.cause = parent.cause or r.unique_id
                continue
            if r.unique_id in self.file_typed:
                res.notes.append(
                    f"{r.ref} has the column types {self.engine.title} reads from "
                    f"{r.relation_name}, since its YAML gives none"
                )
        if unread:
            res.blockers = unread
            return self._refuse(res, m, unread[0])
        if why := self._finer(inputs, tree):
            return self._refuse(res, m, why)
        res.notes += self._rests_on_precision(inputs, tree)
        try:
            res.sql = _rewrite(
                m.compiled_code,
                {r.relation_name: self.names[r.unique_id] for r in inputs if r.relation_name},
                own=m.relation_name,
                incremental=m.materialized == "incremental",
                dialect=self.dialect,
                tree=tree,
                fold=self.engine.name,
            )
        except _Unreadable as e:
            return self._refuse(res, m, str(e))
        names = [self.names[r.unique_id] for r in inputs]
        try:
            selected = self.engine.plan(res.sql, names)
        except adapters.Unplannable as e:
            res.sql = None
            return self._refuse(res, m, str(e))
        except (UnsupportedError, ValueError) as e:  # the front-end's lift refuses it
            res.blockers = self._blockers(res.sql, inputs, e)
            res.sql = None
            return self._refuse(res, m, res.blockers[0])
        res.types = _contract_order(selected, m)
        override = self.p.materializations.get(m.materialized or "view")
        if override and list(res.types) != list(selected):
            res.sql = None
            return self._refuse(
                res,
                m,
                f"its materialization `{m.materialized}` is overridden by `{override}`, so "
                "whether the built table has its contract's column order or its SELECT's is "
                "unknown",
            )
        if why := self._converts(m, res):
            self.converted[m.unique_id] = why
        tables = {n: self.engine.columns(n) for n in names}
        requires, res.not_assumed = self._requires(inputs)
        ensures = self._ensures(m, res)
        report = self._verify(res, tables, requires, ensures, inputs)
        if report is not None:
            self._read(report, m, res, ensures)
            self._blame_nulls(res, inputs, tables, requires, ensures)
        self._mark(m, res, inputs)
        self._settle(m, res, unordered)
        return res

    def _settle(self, m: Relation, res: ModelResult, unordered: list[Relation]) -> None:
        """Mark `m`'s tests not skippable where the table dbt builds is not
        its SELECT, or where they are proved from tests that dbt may not run
        before it, then record the tests proved of the built table: readers
        downstream assume those, and only those, when they do not block
        `dbt build` (#3693)."""
        proved = [t.test for t in res.tests if t.status == "proved" and t.test in self.p.tests]
        reads = {m.unique_id, *(d for t in proved for d in self.p.tests[t].depends_on)}
        hooks = self._hooks_beside(reads)
        why = (
            self._not_the_select(m)
            or (_hooked(hooks) if hooks else None)
            or (_unordered(unordered) if unordered else None)
        )
        if why:
            for t in res.tests:
                t.must_run = True
            if any(t.status == "proved" for t in res.tests):
                res.notes.append(why)
        for t in res.tests:
            # Skipped, a test leaves its failure table as the last run wrote it (Q39).
            if t.test in self.p.tests and self.p.tests[t.test].store_failures:
                t.must_run = True
            if t.status == "proved" and t.test:
                (self.select_only if t.must_run else self.proved).add(t.test)

    def _mark(self, m: Relation, res: ModelResult, inputs: list[Relation]) -> None:
        """Keep `m`'s tests in the build where it reads, directly or through other models,
        a table dbt does not make anew before it: its columns may have older types than the
        ones the proofs read, and a source's rows may be untested. The mark goes on to `m`'s
        readers, unless dbt creates `m`'s table with its contract's types (#6481, #6491,
        #6511, rulings 640, 645 and 647)."""
        found = [o for r in inputs for o in self._older(r)]
        older = list({r.unique_id: r for r in found}.values())
        if older:
            for t in res.tests + res.constraints:
                t.must_run = True
            self.unchecked.update(t.test for t in res.tests if t.status == "proved" and t.test)
            # With a hook that may run before it, `_settle` says why every test runs.
            if not self._hooks_beside([m.unique_id]) and (
                m.contract or any(t.status == "proved" for t in res.tests)
            ):
                res.notes += _older_types(
                    older, self.writers, self.file_writers, self.engine, self.stated
                )
        if not self._made_anew(m):
            self.older[m.unique_id] = [m]
        elif older and not (
            # No issue: the readers' types are the contract's.
            self._contract_table(m) and self.engine.creates_contract and res.contract == []
        ):
            self.older[m.unique_id] = older

    def _older(self, r: Relation) -> list[Relation]:
        """The relations dbt does not make anew that `r`'s column types come from."""
        if not r.is_model and not self._made_anew(r):
            return [r]
        return self.older.get(r.unique_id, [])

    def _made_anew(self, r: Relation) -> bool:
        """Whether each build makes the table or view of `r` anew before its readers, with
        the column types sverify-dbt reads: a model's from its SELECT, a seed's from its
        `column_types`. A snapshot's is never made anew. A source's stated types are assumed,
        and so is that its table doesn't change after its tests, unless the project itself
        writes the table, or the source reads a file and the project writes files: no edge
        of dbt's graph orders that before the readers."""
        if r.resource_type == "source":
            return r.unique_id not in self.writers and not (
                self.file_writers and self.engine.reads_files(r)
            )
        if r.resource_type == "seed":
            return (
                r.full_refresh
                and r.column_types is not None
                and self.engine.recreates_seeds
                and "seed" not in self.p.materializations
            )
        kind = "view" if r.materialized is None else r.materialized  # dbt's default
        return r.is_model and kind in ("table", "view") and kind not in self.p.materializations

    def _contract_table(self, r: Relation) -> bool:
        """Whether each build creates `r`'s table under its enforced contract."""
        return r.is_model and r.contract and r.materialized == "table" and self._made_anew(r)

    def _not_the_select(self, m: Relation) -> str | None:
        """Why the table dbt builds for `m` may hold rows its SELECT does not
        give, so a test proved of the SELECT stays in `dbt build`; None for a
        table or view."""
        keeps = "so dbt build keeps running them"
        if m.unique_id in self.converted:
            return f"{self.converted[m.unique_id]}: its tests hold for its SELECT, {keeps}"
        if self._made_anew(m):
            return None
        kind = m.materialized or "view"
        if kind in self.p.materializations:
            return (
                f"its materialization `{kind}` is overridden by "
                f"`{self.p.materializations[kind]}`, which may write rows its SELECT does not "
                f"give: its tests hold for its SELECT, {keeps}"
            )
        if m.materialized == "incremental":
            key = m.unique_key or []
            return (
                "an incremental model, checked as the SQL was compiled (its "
                "`is_incremental()` block only filters it; sverify-dbt cannot see a filter that "
                "does not read `{{ this }}`, so compile with `dbt compile --full-refresh`): its "
                "tests hold for the full refresh then; an incremental run "
                f"({m.incremental_strategy or 'default strategy'}"
                + (f" on {', '.join(sorted(key))}" if key else "")
                + f") can still break them, {keeps} (proving the incremental branch is a "
                "follow-up)"
            )
        return (
            f"materialized as {kind}, which may write rows its SELECT does not "
            f"give: its tests hold for its SELECT, {keeps}"
        )

    def _converts(self, m: Relation, res: ModelResult) -> str | None:
        """Why the table dbt creates with `m`'s contract may hold other values than its
        SELECT: a column of another type, to which the engine converts the values."""
        assert res.sql is not None
        changed = [
            f"{c} to {t}"
            for c, t in (self._cast_to(m, res) or {}).items()
            if t is not None and self.engine.contract_type(t, res.sql, c, res.types[c]).changes
        ]
        if not changed:
            return None
        return (
            f"{self.engine.title} converts {', '.join(changed)}, as its contract declares, "
            "which may change a value"
        )

    def _refuse(self, res: ModelResult, m: Relation, why: str) -> ModelResult:
        """Refuse `m` before its tests are read: they are listed as not
        checked, so a refused model's tests count in the result."""
        for t in self.tests_by.get(m.unique_id, []):
            res.tests.append(TestResult(test=t.unique_id, name=t.name, label=t.short, kind="test"))
        return res.refuse(why)

    def _blame_nulls(
        self, res: ModelResult, inputs: list[Relation], tables: dict, requires: dict, ensures: list
    ) -> None:
        """For each test unproved because a row may fail it or a NULL may reach it, find the
        `not_null` tests on the inputs under which it holds: sverify suggests
        none for a NULL that comes through an expression. Tries every input
        column no test covers at once, then drops each that the proof does not
        need (`would_hold`)."""
        covered = {r.unique_id: {c.lower() for c in self._not_null(r)} for r in inputs}
        candidates = [
            (r, c)
            for r in inputs
            for c in tables[self.names[r.unique_id]]
            if c.lower() not in covered[r.unique_id]
        ]
        budget = [_BLAME_CALLS]
        for tr, cs in ensures:
            if (
                tr.status != "not_proved"
                or tr.would_hold
                or tr.reason not in ("may_be_false", "may_be_null")
            ):
                continue
            if len(candidates) > _BLAME_COLUMNS or budget[0] < 1:
                why = f"not searched for a source test: {len(candidates)} uncovered input columns"
                tr.why = f"{tr.why}; {why}" if tr.why else why
                continue
            budget[0] -= 1
            held = self._holds_with(res, tables, requires, cs, candidates)
            for pair in list(held or []):
                if budget[0] < 1:
                    break
                rest = [x for x in held or [] if x != pair]
                budget[0] -= 1
                if rest and self._holds_with(res, tables, requires, cs, rest):
                    held = rest
            for r, c in held or []:
                tr.would_hold.setdefault(r.ref, []).append((c, "not_null"))

    def _holds_with(
        self, res: ModelResult, tables: dict, requires: dict, cs: list, extra: list
    ) -> list | None:
        """`extra` (input, column) pairs when the conditions `cs` are proved
        with `IS NOT NULL` on each of them added to `requires`, else None."""
        if not extra:
            return None
        req = {t: list(v) for t, v in requires.items()}
        for r, c in extra:
            req[self.names[r.unique_id]].append(f"{mapping.ident(c)} IS NOT NULL")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                report = self.engine.verify(
                    res.sql,  # type: ignore[arg-type]
                    tables,
                    requires=req,
                    ensures=cs,
                    on_inferred="error",
                    counterexamples=0,
                )
        except UnsupportedError:
            return None
        proved = all(c.portable for c in report.ensures) and not report.needs
        return extra if proved and self._engine_open(report, report.ensures) is None else None

    def _profile_open(self, report: Any) -> tuple[str, ...] | None:
        """The options the engine's own profile leaves open on the model; None
        where the report has no verdict under that profile."""
        m = report.meaning
        return None if m is None or m.semantics != self.engine.semantics else m.open

    def _engine_open(self, report: Any, checked: Sequence[Any]) -> str | None:
        """Why the engine's own profile leaves a test unproved, whose conditions the
        report proves as `checked`, some of `report.ensures`; None when it does not. A test
        is proved only from the verdict on its adapter's engine (F375, #3696).
        Under `semantics="duckdb"` the report's verdict is the engine's own,
        per condition. Under Spark's it is the portable route's, and the
        engine's own is `Report.meaning`: where it leaves no option open,
        every option the plan reads has a basis, and the portable verdict of
        each condition is the engine's (the checker's `profileMeaning`).
        Where it leaves one open, the checker's verdict on each condition decides
        (`Postcondition.meaning`, F685), and without one the test is not proved."""
        if report.semantics == self.engine.semantics:
            return None
        opened = self._profile_open(report)
        if opened is None:
            return (
                f"it holds in sverify's portable semantics, but sverify gave no verdict under "
                f"{self.engine.title}'s own profile"
            )
        if not opened:
            return None
        own = [c.meaning for c in checked]
        if all(r is not None and r.proved for r in own):
            return None
        reached = {o for r in own if r is not None for o in r.tainted_by}
        opts = f" ({', '.join([o for o in opened if o in reached] or opened)})"
        return (
            f"it holds in sverify's portable semantics, but {self.engine.title}'s own profile "
            f"leaves options open{opts} that the proof does not cover yet"
        )

    def _ensures(self, m: Relation, res: ModelResult) -> list[tuple[Any, list]]:
        """The conditions to prove, each with its test or constraint result."""
        # DuckDB and Spark resolve a column name in any case, so `Amount` is `amount` (#4530).
        cols = {c.lower() for c in res.types}
        out: list[tuple[Any, list]] = []
        for t in self.tests_by.get(m.unique_id, []):
            tr = TestResult(test=t.unique_id, name=t.name, label=t.short, kind="test")
            res.tests.append(tr)
            got = mapping.test_conditions(t, side="ensures", table_of=lambda _: None)
            missing = [c for c in got.columns if c.lower() not in cols]
            if got.schema:
                try:
                    bad = got.schema(list(res.types))
                except (ValueError, TypeError) as e:  # an argument that is no column index or count
                    tr.skip(f"sverify cannot read it: {e}; dbt still runs it")
                    continue
                tr.status, tr.why = ("proved", None) if bad is None else ("not_proved", bad)
            elif missing:
                tr.skip(f"the model has no column {', '.join(missing)}")
            elif not got.conditions:
                tr.skip(got.reason or "no condition")
                tr.reason = got.kind
            else:
                if why := self._no_such_name(t, res.types) or self._refuses(
                    got.conditions, res.types
                ):
                    tr.skip(f"{why}; dbt still runs it")
                    continue
                conditions = [_recase(k, res.types) for k in got.conditions]
                tr.conditions = conditions
                out.append((tr, conditions))
        if m.contract:
            pairs = [(c.name, k) for c in m.columns.values() for k in c.constraints]
            pairs += [(None, k) for k in m.constraints]
            for col, k in pairs:
                tr = TestResult(
                    test=None, name=None, label=mapping.constraint_label(k, col), kind="constraint"
                )
                res.constraints.append(tr)
                got = mapping.constraint_conditions(k, col, self.dialect)
                missing = [c for c in got.columns if c.lower() not in cols]
                if missing:
                    tr.skip(f"the model has no column {', '.join(missing)}")
                elif not got.conditions:
                    tr.skip(got.reason or "no condition")
                elif why := self._refuses(got.conditions, res.types):
                    tr.skip(why)
                else:
                    conditions = [_recase(k, res.types) for k in got.conditions]
                    tr.conditions = conditions
                    out.append((tr, conditions))
        return out

    def _verify(
        self,
        res: ModelResult,
        tables: dict,
        requires: dict,
        ensures: list,
        inputs: list[Relation] | None = None,
    ) -> Any:
        """`sv.verify` of the model; a condition sverify cannot read is
        dropped with its reason, and a model it cannot read is refused."""

        def go(req: dict, ens: list) -> Any:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                return self.engine.verify(
                    res.sql,  # type: ignore[arg-type]
                    tables,
                    requires=req,
                    ensures=ens,
                    on_inferred="error",
                    counterexamples=self.counterexamples,
                )

        while True:
            try:
                return go(requires, _checked(ensures))
            except ConditionError as e:  # drop the conditions it names, prove the rest (#699)
                if not self._drop(e, res, requires, ensures):
                    res.refuse(_refusal(e, self.engine))
                    return None
            # A refusal after planning, of the model or a condition, or a condition sverify
            # rejects as written (#3159).
            except (UnsupportedError, *_AS_WRITTEN) as e:
                report = self._isolate(go, res, requires, ensures, e)
                if report is None:
                    res.blockers = self._blockers(res.sql or "", inputs or [], e)
                    res.refuse(res.blockers[0])
                return report

    @staticmethod
    def _isolate(go: Any, res: ModelResult, requires: dict, ensures: list, first: Exception) -> Any:
        """A refusal `ConditionError` does not name (the checker's, after the
        plans exist), or a condition sverify rejects: None if the model fails
        alone, so the caller refuses it, else the report without the input
        tests and tests whose conditions fail on their own."""
        none = {t: [] for t in requires}
        try:
            go(none, [])
        except _REJECTED:
            return None
        # A condition sverify rejects may be an input's (#3159).
        for t, cs in requires.items() if isinstance(first, _AS_WRITTEN) else ():
            for c in list(cs):
                try:
                    go({**none, t: [c]}, [])
                except _REJECTED as e:
                    requires[t] = [x for x in requires[t] if x is not c]
                    res.not_assumed.append(
                        f"{t}: {label(c)}: sverify cannot read it ({_first_line(e)})"
                    )
        for tr, cs in ensures:
            if tr.status == "not_checked":
                continue
            try:
                go(none, cs)
            except _REJECTED as e:
                tr.skip(f"sverify cannot read its condition: {_first_line(e)}")
        try:
            return go(requires, _checked(ensures))
        except _REJECTED:
            return None

    @staticmethod
    def _drop(e: ConditionError, res: ModelResult, requires: dict, ensures: list) -> bool:
        """Drop exactly the conditions `e.failures` names, each where it was
        given (#4935): an input's condition by its table and position, a
        test's by its position among `_checked(ensures)`. A condition with the
        same label elsewhere stays. False if it names none."""
        gone: dict[str, set[int]] = {}
        for f in e.failures:
            if f.side == "requires" and f.table in requires:
                c = requires[f.table][f.position]
                gone.setdefault(f.table, set()).add(f.position)
                res.not_assumed.append(
                    f"{f.table}: {label(c)}: sverify cannot read it ({_first_line(f.error)})"
                )
        for t, at in gone.items():
            requires[t] = [c for i, c in enumerate(requires[t]) if i not in at]
        # One entry per condition passed as `ensures`, in its order: a failure's
        # position there is the test's index here.
        tests = [tr for tr, cs in ensures if tr.status != "not_checked" for _ in cs]
        skipped = {f.position: f.error for f in e.failures if f.side == "ensures"}
        for i, err in skipped.items():
            tests[i].skip(f"sverify cannot read its condition: {_first_line(err)}")
        return bool(gone or skipped)

    def _read(self, report: Any, m: Relation, res: ModelResult, ensures: list) -> None:
        # `report.ensures` is in the order of the conditions given, each
        # with its condition (`Postcondition.condition`).
        results = iter(report.ensures)
        # Under the portable route: `semantics="duckdb"` has the engine's own verdict per
        # condition, with its own reasons.
        own = report.semantics == self.engine.semantics
        unread = () if own else self._profile_open(report) or ()
        needed = [n for n in report.needs if not _portable_only(n, unread)]
        res.needed = _needed(needed, self)
        res.may_fail = [str(i) for i in report.errors if not _portable_only(i, unread)]
        # dbt runs the SQL on its own engine, whose profile may leave a value open
        # (a double sum's order of additions) that the portable semantics fixes.
        opened = self._profile_open(report)
        res.deterministic = report.deterministic and opened is not None and not opened
        if not report.deterministic:
            res.notes.append(
                "two runs may give different results: rows may tie where the query picks "
                f"among them, or {self.engine.title} picks a value the semantics leaves open. "
                "A test that depends on it is not proved"
            )
        res.assumed = [i.shown or i.expr for i in report.assumed]
        for tr, cs in ensures:
            if tr.status == "not_checked":
                continue
            checked = [next(results) for _ in cs]
            if any(r.condition is not c for r, c in zip(checked, cs, strict=True)):
                tr.skip("sverify reported on another condition")
                continue
            # A test is not proved while the model needs source tests: the
            # model may fail first. One whose proof used an inferred bound
            # says so (#701).
            bad = [c for c in checked if not c.portable]
            engine_open = None if bad else self._engine_open(report, checked)
            if engine_open:
                tr.status, tr.why, tr.reason = "not_proved", engine_open, "profile_open"
            elif not bad and not needed:
                tr.status = "proved"
                # The engine's rows meet it whatever an assumed issue does, or dbt runs it.
                tr.must_run = bool(report.assumed) and not all(c.without_assumed for c in checked)
            elif not bad:
                tr.status = "not_proved"
                tr.why = "it holds, but the model may fail without the source tests under 'needs'"
            elif unread and not any(not _portable_only(n, unread) for c in bad for n in c.needs):
                # The search for a counterexample evaluates the portable value, and the
                # engine's may be another (ruling 641 R6).
                tr.status, tr.reason = "not_proved", "profile_open"
                tr.why = (
                    f"{self.engine.title}'s own profile leaves options open "
                    f"({', '.join(unread)}), so sverify cannot tell whether it holds"
                )
            elif bad[0].reason == "needs":
                tr.status = "not_proved"
                tr.why = "proved only with the source tests listed under 'needs'"
            else:
                c = bad[0]
                tr.status = "not_proved"
                tr.why = _why(c, self.engine.title)
                if c.hash_of is not None:
                    tr.why = _hash_why(self._spelled(c.hash_of, m))
                tr.reason = c.reason
                if c.counterexample and not unread:
                    tr.counterexample = str(c.counterexample)
                tr.would_hold = {}
                for n in c.needs:
                    if _portable_only(n, unread):
                        continue
                    tests = tr.would_hold.setdefault(_user_table(n.table, self), [])
                    tests.append(mapping.needed_test(n))
        if not own and opened and any(tr.status == "proved" and tr.conditions for tr, _ in ensures):
            res.notes.append(
                f"{self.engine.title}'s own profile leaves options open ({', '.join(opened)}). "
                f"No proved test depends on them. If {self.engine.title} raises an error there, "
                "the model's build fails"
            )
        if rest := [t for t in res.tests if t.must_run]:
            self.unchecked.update(t.test for t in rest if t.test)
            res.notes.append(_unchecked([t.label for t in rest], report.assumed))
        if m.contract:
            res.contract = self._contract(report, m, res)

    def _contract(self, report: Any, m: Relation, res: ModelResult) -> list[ContractIssue]:
        """The declared columns and types against the proved output schema
        (`Report.output`) and the engine's own types for the compiled SQL."""
        issues: list[ContractIssue] = []
        title = self.engine.title
        name = self.engine.type_name  # of both, so that one type has one name
        proved = {c: name(self.engine.proved_name(t)) for c, t in report.output.items()}
        actual = {c: name(t) for c, t in res.types.items()}
        declared = {self._name(c): c.data_type for c in m.columns.values()}
        for c in declared:
            if c not in actual:
                issues.append(
                    ContractIssue(column=c, problem="declared, but the model has no such column")
                )
        for c in actual:
            if c not in declared:
                issues.append(
                    ContractIssue(column=c, problem="in the model's result, but not declared")
                )
        for c, t in declared.items():
            if c not in actual:
                continue
            if t is None:
                issues.append(ContractIssue(column=c, problem="declared without a data_type"))
                continue
            assert res.sql is not None
            met = self.engine.contract_type(t, res.sql, c, res.types[c]).met
            if met is None:
                res.notes.append(
                    f"column {c}: sverify does not compare the declared {t} with the type in the "
                    f"model's result, since it cannot tell yet what {title} makes of the values"
                )
            elif not met:
                issues.append(
                    ContractIssue(column=c, problem=f"declared {t}, but {title} gives {actual[c]}")
                )
            if proved.get(c) and proved[c] != actual[c]:
                res.notes.append(
                    f"column {c}: sverify's plan has type {proved[c]}, and {title}'s SQL gives "
                    f"{actual[c]}; the contract check uses {title}'s"
                )
        return issues


# ---- helpers ------------------------------------------------------------------


class _Unreadable(Exception):
    pass


def _unchecked(tests: list[str], issues: list[Any]) -> str:
    """Why a model keeps `tests` in `dbt build` where their proof assumes
    that `issues` don't happen (`Report.assumed`). Under dbt nothing checks that. No
    engine surely fails the build where one happens: DuckDB's integer `SUM` is a wider
    integer (duckdb-R6), a double goes to infinity, and Spark raises at a partial
    sum in some orders of the rows only (spark-sum-int; ruling 631)."""
    kinds: dict[str, dict[str, None]] = {}
    for i in issues:
        kinds.setdefault(i.kind, {})[i.shown or i.expr] = None
    named = "; ".join(f"no {k} at " + ", ".join(f"`{e}`" for e in es) for k, es in kinds.items())
    cap = " and a cap on the rows" if "SUM overflow" in kinds else ""
    return (
        f"{', '.join(tests)}: proved under an assumption that dbt does not check ({named}), so "
        f"dbt build keeps running {'it' if len(tests) == 1 else 'them'}. An `accepted_range` test "
        f"on the columns the model reads{cap} can rule it out"
    )


def _older_types(
    older: list[Relation],
    writers: dict[str, Relation],
    file_writers: list[Relation],
    engine: adapters.Engine,
    stated: dict[str, tuple[str, str]],
) -> list[str]:
    """Why a model that reads `older`, directly or through other models, keeps its tests in
    `dbt build` (`_Checker._mark`), and what ends that on `engine`: one note for the sources
    over a table the project builds (`writers`), one for the sources that read a file where
    the project writes files (`file_writers`), one for the refused models with their types from
    where `stated` says and what ends that, and one for the other relations."""
    contract = (
        "An enforced contract on a model in between that is materialized as a table removes this"
    )
    ends = [contract] if engine.creates_contract else []
    notes = []
    if own := [r for r in older if r.unique_id in writers]:
        over = ", ".join(f"{r.ref} (written by {writers[r.unique_id].ref})" for r in own)
        refs = ", ".join(dict.fromkeys(writers[r.unique_id].ref for r in own))
        notes.append(
            f"it reads {over}, directly or through other models: the project builds that table "
            "itself, and dbt's graph has no edge from there to the source, so dbt may test the "
            "source before it builds the table. The proofs assume the source's tests and "
            "stated types, and dbt build keeps running this model's tests. Read the table with "
            f"{refs} instead of source() to remove this"
        )
    others = [r for r in older if r.unique_id not in writers and r.unique_id not in stated]
    if files := [r for r in others if r.resource_type == "source"]:
        shown = ", ".join(r.ref for r in file_writers[:3]) + (
            f" and {len(file_writers) - 3} more" if len(file_writers) > 3 else ""
        )
        notes.append(
            f"it reads {', '.join(r.ref for r in files)}, directly or through other models: that "
            f"source reads a file, and the project may write files itself ({shown}), with no edge "
            "in dbt's graph from there to the source, so dbt may test the source before it "
            "writes the file. The proofs assume the source's tests and stated types, and dbt "
            "build keeps running this model's tests. Reading the model that writes the file with "
            "ref() instead of source() removes this; dbt build may still run the tests of its "
            "readers"
        )
    if rest := [r for r in others if r.resource_type != "source"]:
        if engine.recreates_seeds and (seeds := [r.ref for r in rest if r.resource_type == "seed"]):
            ends.insert(
                0,
                f"`full_refresh: true` in the config of {', '.join(seeds)}, with a type for each "
                "column in `column_types`, removes this for a seed",
            )
        notes.append(
            f"it reads {', '.join(r.ref for r in rest)}, directly or through other models, and "
            "assumes the column types the project states or computes there: dbt does not make "
            "that table anew in each build, so it may have older types, and dbt build keeps "
            "running this model's tests"
        )
    if notes:
        notes[-1] = ". ".join([notes[-1], *ends])
    if refused := [r for r in older if r.unique_id in stated]:
        refs = ", ".join(r.ref for r in refused)
        places = list(dict.fromkeys(stated[r.unique_id][0] for r in refused))
        ends = [stated[r.unique_id][1] for r in refused] if engine.creates_contract else []
        notes.append(
            f"it reads {refs}, directly or through other models, which sverify could not read. "
            f"The proofs assume the column types {' or '.join(places)} gives, and dbt build "
            + ". ".join(["keeps running this model's tests", *ends])
        )
    return notes


def _used(tree: Any, columns: Iterable[str], fold: Callable[..., str]) -> list[str]:
    """The `columns` of a table that the query `tree` may use: those whose name it has
    anywhere, as in `USING (c)`, or all of them where it may read one that it doesn't name.
    `fold` gives a name's spelling in the engine."""
    if (
        any(not isinstance(s.parent, sg.exp.Count) for s in tree.find_all(sg.exp.Star))
        or any(
            (j.args.get("method") or "").upper() == "NATURAL" for j in tree.find_all(sg.exp.Join)
        )
        # `orders AS o (a, b)` gives the columns other names.
        or any(t.args.get("alias") and t.args["alias"].columns for t in tree.find_all(sg.exp.Table))
    ):
        return list(columns)
    named = {fold(i.name, quoted=i.args.get("quoted")) for i in tree.find_all(sg.exp.Identifier)}
    return [c for c in columns if c in named]


def _precision_condition(column: str) -> str:
    """The condition of `_precision_test`, after the column's name. A cast to fewer digits
    cuts, so the two are equal only where the value has no finer ones."""
    return f"= cast({column} as timestamp_ntz(6))"


def _precision_test(column: str) -> str:
    """The YAML of the test that a timestamp has no digits finer than a microsecond."""
    return mapping.dbt_test(column, None, None, _precision_condition(column))


def _squeezed(text: str) -> str:
    return "".join(text.split()).lower()


def _writers(relations: Iterable[Relation], dialect: str) -> dict[str, Relation]:
    """The seed, model or snapshot that writes a source's table, by the source's id: their
    relation names agree in each part both state, without their case. dbt gives an
    ephemeral model no name, and leaves a disabled one out of the manifest's nodes."""
    built: dict[str, list[tuple[sg.exp.Table, Relation]]] = {}
    sources = []
    for r in relations:
        if not r.relation_name or r.materialized == "ephemeral":
            continue
        t = sg.exp.to_table(r.relation_name, dialect=dialect)
        if r.resource_type == "source":
            sources.append((t, r))
        else:
            built.setdefault(t.name.lower(), []).append((t, r))

    def one(a: str, b: str) -> bool:
        return not (a and b) or a.lower() == b.lower()

    return {
        s.unique_id: r
        for t, s in sources
        for o, r in built.get(t.name.lower(), [])
        if one(t.db, o.db) and one(t.catalog, o.catalog)
    }


def _unordered(sources: list[Relation]) -> str:
    """Why a model reading `sources` by their relation names keeps its proved
    tests in `dbt build`: no edge of dbt's graph leads from a source's tests
    to it, so `dbt build --select +model` leaves them out, and a full build
    does not order them first (#4530)."""
    refs = ", ".join(r.ref for r in sources)
    return (
        f"it reads {refs} by relation name, without source(): dbt's graph has no edge from the "
        "tests on it, so a build of the model alone does not run them, and its proofs assume "
        "them; dbt build keeps running its tests"
    )


def _changed_settings(project: Project, engine: adapters.Engine) -> str | None:
    """Why no model of `project` is read: one of its hooks names a setting whose value the
    engine's front-end assumes (`SQLFrontEnd.assumes`), and may change how the models
    are read. None where no hook does."""
    for h in [*project.run_hooks, *project.hooks]:
        if changed := engine.changed_settings(h.sql):
            return (
                f"the {h.when} of {h.node} sets {', '.join(changed)}, and sverify reads the "
                f"project's SQL as {engine.assumes}"
            )
    return None


def _input_names(
    relations: Iterable[Relation], fold: Callable[..., str] = str, dialect: str = "duckdb"
) -> dict[str, str]:
    """A table name per relation, unique across the project: the model's or
    seed's name, `<model>_v<version>` for a versioned model's versions, a
    source's table name, or `<source>__<table>` where two collide. `fold` gives
    the name the engine keeps of an unquoted one. A relation that dbt names in quotes, as
    `"orders"` where the engine keeps `ORDERS`, is `ORDERS__QUOTED`: the query may call it
    `"orders"`, another name than `ORDERS`."""
    rels = list(relations)

    def quoted(r: Relation) -> str:
        if not (_folds_up(fold) and r.relation_name):
            return ""
        this = sg.exp.to_table(r.relation_name, dialect=dialect).this
        kept = isinstance(this, sg.exp.Identifier) and this.quoted and this.name != fold(this.name)
        return "__quoted" if kept else ""

    base = {
        r.unique_id: fold((r.name if r.version is None else f"{r.name}_v{r.version}") + quoted(r))
        for r in rels
    }
    counts = Counter(base.values())
    out = {}
    for r in rels:
        name = base[r.unique_id]
        if counts[name] > 1 and r.resource_type == "source":
            name = f"{r.source_name}__{name}"
        elif counts[name] > 1 and r.resource_type in ("seed", "snapshot"):
            name = f"{r.resource_type}__{name}"
        out[r.unique_id] = fold(name)
    # A generated name that another relation already has (a model `dim_v2` beside
    # `dim` version 2, a model `s__t` beside source `s.t`) gets a suffix (Q53).
    used: set[str] = set()
    for uid in sorted(out):
        name, k = out[uid], 2
        while out[uid] in used:
            out[uid] = fold(f"{name}__{k}")
            k += 1
        used.add(out[uid])
    return out


def _parts(t: sg.exp.Table, fold: Callable[..., str] = str) -> tuple[str, ...]:
    """The name of `t`, by which two relations are one: in lower case, but where `fold`
    keeps names in upper case (Snowflake) as the engine does, a quoted part as written."""
    if not _folds_up(fold):
        return tuple(p.lower() for p in (t.catalog, t.db, t.name) if p)
    return tuple(fold(p.name, quoted=p.quoted) for p in _name_parts(t))


def _folds_up(fold: Callable[..., str]) -> bool:
    return fold("a") == "A"


def _name_parts(t: sg.exp.Table) -> list[Any]:
    return [p for p in (t.args.get("catalog"), t.args.get("db"), t.this) if p]


def _name_of(t: sg.exp.Table, fold: Callable[..., str] = str) -> sg.exp.Identifier:
    """What the query calls `t`, a table it gives no alias."""
    quoted = _folds_up(fold) and t.this.quoted and t.name != fold(t.name)
    return sg.exp.to_identifier(t.name, quoted=quoted or None)


def _called(t: sg.exp.Table, tree: sg.exp.Expr, dialect: str, fold: Callable[..., str]) -> str:
    """The alias that keeps what the query calls `t`, for a table that gets another name. A
    quoted name no column is read by, as in `with orders as (select * from "orders")`, is
    left out: the engine keeps it apart from `ORDERS`, and sverify refuses the two names."""
    name = _name_of(t, fold)
    if name.quoted and not any(
        isinstance(i := c.args.get("table"), sg.exp.Identifier) and i.quoted and i.name == name.name
        for c in tree.find_all(sg.exp.Column)
    ):
        return ""
    return f" AS {name.sql(dialect)}"


def _check_ctes(tree: sg.exp.Expr, ctes: Container[int], fold: Callable[..., str]) -> None:
    """Refuse a CTE whose name another CTE, or a table read by a bare name, has in another
    case, where the engine keeps the two apart: `"orders"` beside `orders`."""
    ids = [c.args["alias"].this for c in tree.find_all(sg.exp.CTE)]
    ids += [t.this for t in tree.find_all(sg.exp.Table) if id(t) in ctes]
    seen: dict[str, str] = {}
    for n in sorted({fold(i.name, quoted=i.quoted) for i in ids}):
        if (other := seen.setdefault(n.upper(), n)) != n:
            raise _Unreadable(
                f"it has the names {other} and {n}, which differ only in case: they are two "
                "names to the engine, and sverify does not tell them apart; rename the CTE"
            )


def _quoted(name: str, dialect: str) -> str:
    return sg.exp.to_identifier(name, quoted=True).sql(dialect)


def _parse(sql: str, dialect: str) -> sg.exp.Expr:
    """`sql` parsed in `dialect`; `_Unreadable` if it does not parse, or is not
    one query (DuckDB would run the statements after the first where it describes
    the model)."""
    try:
        tree = sg.parse_one(sql, read=dialect)
    except sg.errors.SqlglotError as e:  # a ParseError, or a TokenError
        raise _Unreadable(f"the compiled SQL does not parse: {_first_line(e)}") from e
    if not isinstance(tree, sg.exp.Query):
        raise _Unreadable(
            "the compiled SQL is not one SELECT query: drop its `;` and what follows"
            if isinstance(tree, sg.exp.Block)
            else "the compiled SQL is not a SELECT query: write it as a SELECT"
        )
    return tree


def _span(parts: Iterable[Any]) -> tuple[int, int]:
    """Where the name of identifiers `parts` stands in the SQL, as the tokenizer
    recorded it; `_Unreadable` where it did not."""
    at = [(p.meta.get("start"), p.meta.get("end")) for p in parts]
    if not at or any(start is None or end is None for start, end in at):
        raise _Unreadable("sverify-dbt cannot tell where it names one of its relations")
    return min(start for start, _ in at), max(end for _, end in at) + 1


def _rewrite(
    sql: str,
    inputs: dict[str, str],
    *,
    dialect: str,
    own: str | None = None,
    incremental: bool = False,
    tree: sg.exp.Expr | None = None,
    fold: Callable[..., str] = str,
) -> str:
    """The query `sql` in `dialect` with each relation of `inputs` (dbt's
    `relation_name`) read by its input name, keeping what the query calls it
    (its alias with its column names, else its table name). A CTE named like an
    input is renamed, so the input's bare name reads the input and not the CTE
    (#3697), in the case `fold` gives an unquoted name. The rest is the text as
    written: the lift's checks look for what SQLGlot's tree, `tree`, no longer
    shows (`INTERVAL '1 day ago'`, #5295)."""
    tree = _parse(sql, dialect) if tree is None else tree
    edits: list[tuple[int, int, str]] = []
    wanted: dict[tuple[str, ...], str] = {}
    for rel, name in inputs.items():
        parts = _parts(sg.exp.to_table(rel, dialect=dialect), fold)
        if wanted.setdefault(parts, name) != name:
            # Two relations that differ in case only (two files `A.csv` and
            # `a.csv`) would read as one input and share its guarantees.
            raise _Unreadable(
                f"two of its inputs, {rel} and another, differ only in letter case: sverify "
                "reads them as one relation, so it cannot tell them apart"
            )
    ctes = _cte_reads(tree)
    if _folds_up(fold):
        _check_ctes(tree, ctes, fold)

    own_parts = _parts(sg.exp.to_table(own, dialect=dialect), fold) if own else None
    unknown = []
    for t in list(tree.find_all(sg.exp.Table)):
        if isinstance(t.this, sg.exp.GenerateSeries):
            continue  # `range(…)` reads no data
        if not isinstance(t.this, sg.exp.Identifier):
            # A table function (`read_csv('…')`) opens a file or URL when
            # DuckDB binds it in `DESCRIBE`: refuse before any DuckDB call.
            raise _Unreadable(
                f"it reads {t.this.sql(dialect)}, a table function; sverify-dbt reads "
                "the refs and sources of the model, never a file or URL: load it as a "
                "seed or a source and read it with {{ ref() }} or {{ source() }}"
            )
        if id(t) in ctes:
            continue
        if modifiers := _modifiers(t):
            raise _Unreadable(
                f"it reads {t.sql(dialect)} with {modifiers}, which the rewrite to the input's "
                "name would drop: sverify-dbt does not read it yet; select from a model or "
                "source that does it"
            )
        name = wanted.get(_parts(t, fold))
        if name is None and own_parts and _parts(t, fold) == own_parts:
            if not incremental:
                raise _Unreadable(
                    "it reads its own table, `{{ this }}`, so its rows depend on those of the "
                    "run before, which sverify does not read"
                )
            raise _Unreadable(
                "it reads its own table, `{{ this }}`. If this compile rendered the "
                "`is_incremental()` branch, as one does once the model has run, compile with "
                "`dbt compile --full-refresh`. If you did, the model reads `{{ this }}` outside "
                "that branch too, so its rows depend on those of the run before, which sverify "
                "does not read"
            )
        if name is None:
            unknown.append(t.sql(dialect))
            continue
        alias = t.args.get("alias")
        new = _quoted(name, dialect)
        if alias and alias.columns:
            # sverify reads a column list on a table by the table's own column
            # names, and on a subquery by position as the engines do (#3773).
            new = f"(SELECT * FROM {new})"
        if not (alias and alias.this) and (t.name != name or (alias and alias.columns)):
            new += _called(t, tree, dialect, fold)
        edits.append((*_span(_name_parts(t)), new))
    if unknown:
        raise _Unreadable(
            f"it reads {', '.join(dict.fromkeys(unknown))}, which is no ref or source of the "
            "model (a hard-coded table name, or one a macro wrote); read it with "
            "{{ ref() }} or {{ source() }}"
        )
    edits += _renamed_ctes(tree, ctes, {n.lower() for n in inputs.values()}, dialect, fold)
    edits += _without_schema(tree, ctes, dialect, fold)
    for start, end, new in sorted(edits, reverse=True):
        sql = sql[:start] + new + sql[end:]
    return sql


def _without_schema(
    tree: sg.exp.Expr, ctes: dict, dialect: str, fold: Callable[..., str]
) -> list[tuple[int, int, str]]:
    """The edits that take the schema off each column written as `{{ ref('orders') }}.id`, as the
    rewritten query reads the relation under its table name alone. `_Unreadable` where another
    source in scope has that name, such as the `orders` of a second schema: it would be read
    instead (#7036)."""
    edits = []
    for c in tree.find_all(sg.exp.Column):
        if not c.db:
            continue
        path = _parts(
            sg.exp.Table(
                **{"this": c.args["table"], "db": c.args["db"], "catalog": c.args.get("catalog")}
            ),
            fold,
        )
        around, below = set(), c
        while (above := below.parent) is not None:
            # A CTE's body doesn't see the tables of the query that defines it.
            if not isinstance(below, sg.exp.With):
                around.add(id(above))
            below = above
        named = [
            t
            for t in tree.find_all(sg.exp.Table, sg.exp.DerivedTable)
            if t.alias_or_name.lower() == c.table.lower() and id(t.parent_select) in around
        ]
        if not named:
            continue  # a struct's field
        if not all(
            isinstance(t, sg.exp.Table)
            and not t.args.get("alias")
            and id(t) not in ctes
            and _parts(t, fold)[-len(path) :] == path
            for t in named
        ):
            raise _Unreadable(
                f"sverify-dbt cannot tell which table {c.sql(dialect)} names; give each "
                "relation in FROM an alias and write the column with it, as in "
                f"from {{{{ ref('orders') }}}} as o and o.{c.name}"
            )
        start, _ = _span([c.args.get("catalog") or c.args["db"]])
        edits.append((start, _span([c.args["table"]])[0], ""))
    return edits


def _contract_order(types: dict[str, str], m: Relation) -> dict[str, str]:
    """The columns in the order of the table dbt builds. It creates an enforced contract's
    table (an incremental model's first one too) with the contract's columns in the
    contract's order and inserts the model's rows by name, so a schema test, or a model
    that reads the table by position, sees that order. A view, or a table without a
    contract, has its SELECT's order, and a model whose columns the contract does not
    match stays as it is: the mismatch is a contract issue (#4526)."""
    by_lower = {c.lower(): c for c in types}
    declared = [c.lower() for c in m.columns]
    if (
        not m.contract
        or m.materialized not in ("table", "incremental")
        or sorted(declared) != sorted(by_lower)
    ):
        return types
    return {by_lower[c]: types[by_lower[c]] for c in declared}


#: What a table of a query says beside its name, schema and alias (sqlglot's
#: `Table` arguments), in words.
_MODIFIERS = {
    "pivots": "PIVOT or UNPIVOT",
    "when": "a historical read",
    "version": "a historical read",
    "system_time": "a historical read",
    "sample": "TABLESAMPLE",
}
_PLAIN = {"this", "db", "catalog", "alias"}


def _modifiers(t: sg.exp.Table) -> str:
    """What the query asks of table `t` beyond reading it, which a table rebuilt from its
    name and alias would lose (#4520): `UNPIVOT` turns one row into several, a historical
    read or a sample reads other rows. Empty for a plain read."""
    found = [k for k, v in t.args.items() if v and k not in _PLAIN]
    return ", ".join(dict.fromkeys(_MODIFIERS.get(k, f"`{k}`") for k in found))


def _cte_reads(tree: sg.exp.Expr) -> dict[int, tuple[sg.exp.Table, sg.exp.Expr]]:
    """The tables of `tree` that read a CTE, by `id`, each with the CTE it
    reads: sqlglot's scopes resolve its name to the CTE. A CTE's own body
    reads the table of that name."""
    out: dict[int, tuple[sg.exp.Table, sg.exp.Expr]] = {}
    try:
        scopes = traverse_scope(tree)
    except sg.errors.SqlglotError as e:
        raise _Unreadable(f"sverify-dbt cannot tell its CTEs apart: {_first_line(e)}") from e
    for scope in scopes:
        for t in scope.tables:
            # Identifiers fold case as the engines do, as `_parts` and
            # `_rename_ctes` do; sqlglot's own lookup is exact, and leaves a
            # differently cased CTE name as an unresolved table in `sources`.
            name = t.alias_or_name.lower()
            src = next(
                (s for k, s in scope.sources.items() if isinstance(s, Scope) and k.lower() == name),
                None,
            )
            if isinstance(src, Scope) and (cte := src.expression.parent) is not None:
                out[id(t)] = (t, cte)
    return out


def _renamed_ctes(
    tree: sg.exp.Expr, reads: dict, taken: set[str], dialect: str, fold: Callable[..., str]
) -> list[tuple[int, int, str]]:
    """The edits of the SQL that rename each CTE of `tree` whose name is in `taken`
    (an input's), and the tables in `reads` that read it, keeping what the query
    calls them."""
    ctes = list(tree.find_all(sg.exp.CTE))
    names = {c.alias_or_name.lower() for c in ctes} | taken
    renamed: dict[int, str] = {}
    edits = []
    for c in ctes:
        old = c.alias_or_name
        if old.lower() not in taken:
            continue
        new = fold(f"{old}__cte")
        while new.lower() in names:
            new += "_"
        names.add(new.lower())
        renamed[id(c)] = new
        edits.append((*_span([c.args["alias"].this]), _quoted(new, dialect)))
    for t, cte in reads.values():
        new = renamed.get(id(cte))
        if new is None:
            continue
        kept = "" if t.alias else _called(t, tree, dialect, fold)
        edits.append((*_span(_name_parts(t)), _quoted(new, dialect) + kept))
    return edits


def _checked(ensures: list) -> list:
    """The conditions of the tests still to check, in order."""
    return [c for tr, cs in ensures if tr.status != "not_checked" for c in cs]


def _refusal(e: BaseException, engine: adapters.Engine) -> str:
    """sverify's refusal of a model, in the user's terms: why sverify refuses
    it and what to do instead, from the refusal's fields (`why`, `hint`),
    never its message's words (#4945). Another exception keeps all of its
    message."""
    if not isinstance(e, UnsupportedError):
        return f"{CANNOT}{' '.join(str(e).split()) or type(e).__name__}"
    # The lift's hint for a clock function, in dbt's terms; `random()` and
    # `uuid()` keep the lift's own.
    hint = engine.clock_hint if e.reads_clock else e.hint
    why = " ".join(e.why.split()) or type(e).__name__
    hint = _in_sql(" ".join(hint.split())) if hint else None
    return f"{CANNOT}{why}" + (f"; {hint}" if hint else "")


#: The part of a refusal's hint that names Ibis, with the word that joins it to the rest.
_IBIS = re.compile(
    r"(?:^|(?:; until then)?,? (?:or )?)(?:write|compute|cast)(?: \w+){1,3} in Ibis(?:, or )?"
)


def _in_sql(hint: str) -> str:
    """`hint` without the advice to use Ibis, since a dbt model is SQL."""
    return _IBIS.sub("", hint)


_WHY = {
    "lenses": "proved only for some row orders {engine} may pick",
    "not_a_key": "the tests upstream do not make it a key",
    "open_measure": "a quantile, a median or a black box has results the proof does not cover yet",
    "ties": "rows may tie in an ORDER BY, so {engine} picks which rows it keeps",
    "always_false": "every row fails it",
    "may_be_false": "sverify cannot rule out a row that fails it, from the tests upstream",
    "may_be_null": "sverify cannot rule out a row that fails it, from the tests upstream",
    "may_raise": "its own arithmetic may raise on a row the tests upstream allow",
    "not_proved_kind": "sverify checks this kind of condition on data only",
}


def _why(c: Any, engine: str) -> str:
    """Why a condition is not proved, in a dbt user's terms
    (`Postcondition.reason`; its `why` speaks of `sv.unique` and
    `requires`)."""
    if c.reason == "profile_open":
        # Names the options, pinned or open (#3175).
        return c.why
    why = _WHY.get(c.reason)
    return why.format(engine=engine) if why else f"sverify only knows it is {c.value}"


def _hash_why(columns: Sequence[str]) -> str:
    """Why the `unique` test of a hash is not proved, with the test to add on the model's
    `columns` that the hash is computed from, if the model has them all."""
    why = (
        "it is a hash: two values can have the same one, so no test of the columns it is "
        "computed from proves it unique"
    )
    if not columns:
        return why
    names = ", ".join(columns)
    test = "unique" if len(columns) == 1 else "dbt_utils.unique_combination_of_columns"
    return (
        f"{why}. A {test} test of {names} may be proved. "
        "Keep this one too: rows that differ there can still have the same hash"
    )


def _user_table(name: str, checker: _Checker) -> str:
    uid = checker.by_input.get(name)
    return checker.p.relations[uid].ref if uid else name


#: The kind of the portable semantics' error at `UPPER` and `LOWER`.
_CASE_ERROR = "text the engines' case mapping treats differently"


def _portable_only(found: Any, opened: tuple[str, ...]) -> bool:
    """Whether `found`, an `Issue` or a `Needed`, speaks of the error that the portable
    semantics has at `UPPER` and `LOWER`, where the engine's own profile leaves
    `case_mapping` open: the report doesn't name it (ruling 641 R5)."""
    if "case_mapping" not in opened:
        return False
    if (kind := getattr(found, "kind", None)) is not None:
        return kind == _CASE_ERROR
    # A `Needed` names no issue where the argument is itself an expression. Of the
    # conditions sverify infers, only this error's search for a character.
    return " NOT regexp_matches(" in found.sql


def _needed(needs: list[Any], checker: _Checker) -> list[NeededTest]:
    """`Report.needs` as tests to add to the inputs."""
    out = []
    for n in needs:
        issue = n.issue
        # A test on the table, not on the column, unless it is a range or not-null (Q74).
        column, test = mapping.needed_test(n)
        out.append(
            NeededTest(
                on=_user_table(n.table, checker),
                column=column,
                test=test,
                why=(f"{issue.kind} in `{issue.shown or issue.expr}` otherwise" if issue else None),
                condition=n.sql,
            )
        )
    return out
