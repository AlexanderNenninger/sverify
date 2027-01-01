"""A dbt project as `dbt compile` leaves it: `target/manifest.json`, and
`target/catalog.json` when `dbt docs generate` wrote one.

Only what the check needs is read: models with their compiled SQL, the
sources and seeds they read with their column types, and the generic tests.
"""

from __future__ import annotations

import csv
import json
import re
import warnings
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Column:
    """A column as the project declares it."""

    name: str
    data_type: str | None = None
    constraints: list[dict[str, Any]] = field(default_factory=list)
    quoted: bool = False
    """`quote: true`: dbt writes the name in quotes, so the engine keeps its case."""


@dataclass
class Relation:
    """A model, source, seed or snapshot: anything a model can read."""

    unique_id: str
    resource_type: str
    name: str
    relation_name: str | None
    columns: dict[str, Column]
    """The declared columns (YAML), with their types and constraints."""
    catalog: dict[str, str] | None = None
    """The column types in catalog.json, in order, when it has the relation."""
    source_name: str | None = None
    external: bool = False
    """A source dbt-duckdb reads from files (`meta.external_location`): its
    `relation_name` is the file's path, quoted."""
    plugin: bool = False
    """A source a dbt-duckdb plugin loads (`meta.plugin`), from a file or another system."""
    path: str | None = None
    compiled_code: str | None = None
    language: str = "sql"
    materialized: str | None = None
    unique_key: list[str] | None = None
    """An incremental model's `unique_key`, as a list."""
    incremental_strategy: str | None = None
    depends_on: list[str] = field(default_factory=list)
    contract: bool = False
    constraints: list[dict[str, Any]] = field(default_factory=list)
    """Model-level constraints (`constraints:` beside `columns:`)."""
    version: int | float | str | None = None
    """A versioned model's version (`ref('dim', v=2)`)."""
    header: list[str] | None = None
    """A seed's columns, from its CSV's header; None when the file is not
    there."""
    column_types: dict[str, str] | None = None
    """A seed's types from its `column_types`, by its CSV's columns; None where a column has
    none there, so dbt infers one from the values."""
    full_refresh: bool = False
    """The config sets `full_refresh: true`, which wins over dbt's flag."""

    @property
    def is_model(self) -> bool:
        return self.resource_type == "model"

    @property
    def ref(self) -> str:
        """The relation as the user writes it in Jinja."""
        if self.resource_type == "source":
            return f"source('{self.source_name}', '{self.name}')"
        if self.version is not None:
            return f"ref('{self.name}', v={self.version!r})"
        return f"ref('{self.name}')"

    def declared_types(self) -> dict[str, str] | None:
        """The column types the project states: catalog.json's, else the
        YAML's `data_type`s (a seed's `column_types` among them), if every
        column has one; None otherwise. A seed's columns are its CSV's, so
        types for some of them type no table (#3720). A catalog that names
        other columns than the seed's CSV is a stale one (the CSV changed after
        `dbt seed`), and types nothing (#4530). So is one that lacks a column of
        a model's YAML (ruling 640)."""
        if self.catalog and not self._stale_catalog():
            return dict(self.catalog)
        if self.resource_type == "seed" and self.header is None:
            return None  # the YAML may name some columns of the CSV only
        if self.resource_type == "snapshot":
            # dbt adds `dbt_scd_id`, `dbt_updated_at`, `dbt_valid_from` and `dbt_valid_to`
            # (under the configured names) to the table: the YAML's columns are not all
            # of them (#4527).
            return None
        names = self._names()
        if not names or self.untyped():
            return None
        typed = {c.name.lower(): c.data_type for c in self.columns.values()}
        return {n: typed[n.lower()] for n in names}  # type: ignore[misc]

    def _stale_catalog(self) -> bool:
        """The catalog lists other columns than the seed's CSV header, or not all of the
        model's YAML."""
        if self.catalog is None:
            return False
        if self.is_model:
            return not {n.lower() for n in self.columns} <= {n.lower() for n in self.catalog}
        if self.header is None:
            return False
        return {n.lower() for n in self.header} != {n.lower() for n in self.catalog}

    def untyped(self) -> list[str]:
        """The columns the project gives no type, without catalog.json."""
        typed = {c.name.lower() for c in self.columns.values() if c.data_type}
        return [n for n in self._names() if n.lower() not in typed]

    def _names(self) -> list[str]:
        return self.header if self.header is not None else list(self.columns)


@dataclass
class Test:
    """A data test: generic (`not_null`, `dbt_utils.accepted_range`, …)
    or singular (a SQL file of its own, `name` None)."""

    __test__ = False  # not a pytest class

    unique_id: str
    name: str
    """The test node's name, as `dbt ls` and selectors know it."""
    kind: str | None
    """The generic test, with its package: `not_null`,
    `dbt_utils.accepted_range`; None for a singular test."""
    kwargs: dict[str, Any]
    on: str | None
    """The unique id of the relation the test is on."""
    column: str | None
    depends_on: list[str]
    severity: str = "error"
    where: str | None = None
    error_if: str = "!= 0"
    warn_if: str = "!= 0"
    fail_calc: str = "count(*)"
    store_failures: bool = False
    """The test writes its failing rows to a table: dbt only refreshes it
    when it runs the test."""
    dialect: str = "duckdb"
    """The SQL its arguments are written in (`expression`, `where`): the
    adapter's."""
    macro: str | None = None
    """The macro dbt runs for a generic test, from its `depends_on.macros`:
    `macro.dbt.test_not_null`, or a project's or package's own
    `test_not_null` that overrides it, or the root project's
    `default__test_not_null` it dispatches to; `""` where the manifest names
    none. Where the root project overrides a macro that builds the SQL of
    every test (`get_test_sql`, `get_where_subquery`, `get_limit_subquery_sql`
    or the test materialization), that macro: the test checks what it
    makes of the rows.
    None for a test built by hand, taken to run the macro its `kind` names."""
    fqn: list[str] = field(default_factory=list)
    """Its package, directories and name, as dbt's `fqn` selector reads them."""
    limit: Any = None
    """The test's `limit` config: dbt keeps that many failing rows, so `0`
    leaves none to fail it."""
    column_is_expression: bool = False
    """`column` is SQL text (`lower(name)`), not a column name: dbt writes it
    into the test's query as it is, quoted only with `quote: true`."""
    parent: str | None = None
    """The unique id of the relation a `relationships` test or a foreign key
    names as its parent (`to`, `pk_table_name`), where that is a `ref` or
    `source` of a relation the test depends on."""

    @property
    def parent_argument(self) -> Any:
        """The parent argument as written (`ref('p')`), None where the test
        names none: dbt_constraints' `pk_table_name` first, as its macro does,
        then `to`."""
        return self.kwargs.get("pk_table_name") or self.kwargs.get("to")

    @property
    def blocks(self) -> bool:
        """`dbt build` skips everything downstream when the test fails: it
        has severity error and fails on any failing row, which `limit: 0`
        keeps it from seeing."""
        return (
            self.severity.lower() == "error"
            and (self.limit is None or (isinstance(self.limit, int) and self.limit > 0))
            and _norm(self.error_if) == "!=0"
            and _norm(self.fail_calc) == "count(*)"
        )

    @property
    def fails_if(self) -> tuple[str, ...]:
        """The comparisons of `fail_calc` that fail the test or make it
        warn: `warn_if`, and `error_if` under severity error. dbt computes
        `fail_calc` over the test's failing rows and compares it with each
        (`get_test_sql`)."""
        if self.severity.lower() == "error":
            return (self.warn_if, self.error_if)
        return (self.warn_if,)

    @property
    def strict(self) -> bool:
        """The test fails or warns on any failing row: `count(*)` with dbt's
        default thresholds. Any other lets some rows fail."""
        return _norm(self.fail_calc) == "count(*)" and all(_norm(c) == "!=0" for c in self.fails_if)

    @property
    def columns(self) -> tuple[str, ...] | None:
        """The columns a multi-column test names (`combination_of_columns`,
        `column_list`, dbt_constraints' `column_names`): None where it names
        none, `()` where the argument is no list of column names (`[null]`, a
        bare string), which nothing reads as columns (#2414)."""
        kw = self.kwargs
        raw = kw.get("combination_of_columns") or kw.get("column_list") or kw.get("column_names")
        if not raw:
            return None
        if isinstance(raw, list) and all(isinstance(c, str) and c for c in raw):
            return tuple(_unquoted(c) for c in raw)
        return ()

    @property
    def short(self) -> str:
        """`not_null(order_id)`, `accepted_values(status)`: the test in a
        report line."""
        what = self.kind or "singular test"
        if self.kwargs.get("expression"):
            col = f"{self.column} " if self.column else ""
            return f"{what}({col}{self.kwargs['expression']})"
        listed = self.kwargs.get("combination_of_columns") or self.kwargs.get("column_names")
        named = self.columns if listed else None
        cols = named or ((self.column,) if self.column else ())
        return f"{what}({', '.join(cols)})" if cols else what


def _dispatched(macro: str, overrides: dict[str, str]) -> str:
    """The macro dbt runs for a test macro `macro`: the root project's
    `<adapter>__test_<name>` or `default__test_<name>`, where it has one, else
    `macro` itself."""
    return overrides.get(macro.rpartition(".")[2], macro)


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "").lower()


@dataclass(frozen=True)
class Hook:
    """A pre-hook or post-hook of a node: SQL dbt runs right before or after
    the node, which may write to any relation (ruling 437). A Python model counts as one:
    dbt gives its code the connection, and sverify-dbt doesn't read it (ruling 652). Or an
    `on-run-start` or `on-run-end` hook of a project (`Project.run_hooks`)."""

    node: str
    """The unique id of the node it is configured on, or of its operation."""
    when: str
    """`pre-hook`, `post-hook`, `on-run-start`, `on-run-end` or, for a model in another
    language than SQL, `python model`."""
    sql: str
    """As written, its Jinja unrendered; empty for a Python model."""


def writers_named(hooks: Iterable[Hook]) -> str:
    """What `hooks` are, for a message: `hooks`, `Python models` or both."""
    whens = {h.when for h in hooks}
    # A hook's name ends in `-hook`, and a model's in its language and `model`.
    models = sorted(w.capitalize() + "s" for w in whens if w.endswith(" model"))
    return " and ".join([*(["hooks"] if len(whens) > len(models) else []), *models])


@dataclass
class Project:
    """The parts of a compiled dbt project the check reads."""

    root: Path
    name: str
    relations: dict[str, Relation]
    tests: dict[str, Test]
    unit_tests: list[str]
    adapter: str
    dbt_version: str
    hooks: list[Hook] = field(default_factory=list)
    """The non-empty hooks of every node, whatever its kind or package, but
    an `operation`: that is an `on-run-start` or `on-run-end` hook itself,
    and dbt runs no hook of its config. The Python models are here too."""
    run_hooks: list[Hook] = field(default_factory=list)
    """The `on-run-start` and `on-run-end` hooks, one operation each."""
    materializations: dict[str, str] = field(default_factory=dict)
    """The materializations a project or an installed package overrides, each
    with the unique id of its macro (`view`: `macro.proj.materialization_view_duckdb`):
    dbt builds a model so with that macro, not its own. `seed` is also there where one
    overrides a macro that makes a seed's table."""

    @property
    def models(self) -> list[Relation]:
        """The models, upstream first (a topological order of `depends_on`)."""
        out: list[Relation] = []
        seen: set[str] = set()

        def visit(uid: str) -> None:
            if uid in seen or uid not in self.relations:
                return
            seen.add(uid)
            for d in self.relations[uid].depends_on:
                visit(d)
            if self.relations[uid].is_model:
                out.append(self.relations[uid])

        for uid in sorted(self.relations):
            visit(uid)
        return out

    def tests_on(self, uid: str | None) -> list[Test]:
        """The tests on relation `uid`; with None, those on no single one."""
        return [t for t in self.tests.values() if t.on == uid]

    def tests_by_relation(self) -> dict[str | None, list[Test]]:
        """The tests by the relation they are on, as `tests` holds them now.
        A check reads it once, since every model asks for its own tests and
        its inputs'; a cached index would go stale when a caller edits
        `tests` (#4530)."""
        out: dict[str | None, list[Test]] = {}
        for t in self.tests.values():
            out.setdefault(t.on, []).append(t)
        return out


class ProjectError(Exception):
    """The project cannot be read: no manifest, or an adapter no installed
    sverify profile reads."""


def load(project: str | Path, target_path: str | Path = "target") -> Project:
    """Read `<project>/<target_path>/manifest.json` (and `catalog.json`).

    Raises:
        ProjectError: There is no manifest (run `dbt compile` first), or no
            installed sverify profile reads the project's adapter
            (`sverify_dbt.adapters`).
    """
    root = Path(project)
    target = root / target_path
    path = target / "manifest.json"
    if not path.is_file():
        raise ProjectError(f"no {path}: run `dbt compile` in {root} first")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    meta = manifest.get("metadata", {})
    schema = str(meta.get("dbt_schema_version") or "")
    if not schema.endswith("/manifest/v12.json"):
        warnings.warn(
            f"sverify-dbt reads dbt manifests of schema v12 (dbt-core 1.10 to 1.12); this one is "
            f"{schema.rsplit('/', 1)[-1].removesuffix('.json') or 'of unknown version'}, so tests "
            "may be attached to the wrong model",
            stacklevel=2,
        )
    adapter = meta.get("adapter_type") or "unknown"
    from sverify_dbt.adapters import plugin  # it reads `ProjectError` from here

    plugin(adapter)
    catalog = _catalog(target / "catalog.json")
    install = _install_path(root)
    relations: dict[str, Relation] = {}
    for uid, n in [*manifest["nodes"].items(), *manifest["sources"].items()]:
        kind = n["resource_type"]
        if kind not in ("model", "seed", "snapshot", "source"):
            continue
        config = n.get("config") or {}
        columns = {
            name: Column(
                name,
                c.get("data_type"),
                list(c.get("constraints") or []),
                quoted=bool(c.get("quote")),
            )
            for name, c in (n.get("columns") or {}).items()
        }
        file = _file(n, install, meta.get("project_name"))
        header = _header(root / (file or ""), config) if kind == "seed" else None
        column_types = config.get("column_types") or {}
        if kind == "seed":
            for name, t in column_types.items():
                # dbt's seed macro matches `column_types` by exact name
                # (`column_override.get(col_name)`): a key that differs from
                # the CSV's column in case types nothing, and the column keeps
                # the type dbt infers (#4530).
                if header is None or name in header:
                    columns.setdefault(name, Column(name)).data_type = t
        contract = (config.get("contract") or {}).get("enforced")
        relations[uid] = Relation(
            unique_id=uid,
            resource_type=kind,
            name=n["name"],
            relation_name=n.get("relation_name"),
            columns=columns,
            catalog=catalog.get(uid),
            source_name=n.get("source_name"),
            # dbt-duckdb reads the location from `meta` and from `config`, which wins (Q52).
            external=kind == "source"
            and bool(((n.get("meta") or {}) | config).get("external_location")),
            plugin=kind == "source" and "plugin" in ((n.get("meta") or {}) | config),
            path=file,
            compiled_code=n.get("compiled_code"),
            language=n.get("language") or "sql",
            materialized=config.get("materialized"),
            unique_key=(
                [config["unique_key"]]
                if isinstance(config.get("unique_key"), str)
                else list(config["unique_key"])
                if config.get("unique_key")
                else None
            ),
            incremental_strategy=config.get("incremental_strategy"),
            depends_on=list((n.get("depends_on") or {}).get("nodes") or []),
            contract=bool(contract),
            constraints=list(n.get("constraints") or []),
            version=n.get("version"),
            header=header,
            column_types=(
                {c: column_types[c] for c in header}
                if kind == "seed" and header and all(column_types.get(c) for c in header)
                else None
            ),
            full_refresh=config.get("full_refresh") is True,
        )
    # A generic test's macro dispatches to `<adapter>__test_<name>` or
    # `default__test_<name>`, which dbt looks for in the root project first.
    project = meta.get("project_name")
    macros_ = [
        (pkg, name, uid)
        for uid in sorted(manifest.get("macros") or {})
        for pkg, _, name in [uid.removeprefix("macro.").partition(".")]
    ]
    overrides = {
        name.split("__", 1)[1]: uid
        for pkg, name, uid in macros_
        if pkg == project and re.fullmatch(rf"(?:default|{adapter})__test_\w+", name)
    }
    # A root-project macro of dbt's that builds the SQL every test runs (the
    # `where` filter, the failure count) changes what a test checks, and
    # dbt's own macros are never in the root project (#4530).
    runs_test = next(
        (
            uid
            for pkg, name, uid in macros_
            if pkg == project
            and re.fullmatch(
                rf"(?:(?:default|{adapter})__)?(?:get_test_sql|get_where_subquery"
                rf"|get_limit_subquery_sql)|materialization_test_(?:default|{adapter})",
                name,
            )
        ),
        None,
    )
    # The materializations a project or package overrides: dbt takes an
    # installed package's like the root's, before its own and the adapter's.
    core = {"dbt", f"dbt_{adapter}"}
    materializations = {
        m[1]: uid
        for pkg, name, uid in macros_
        if pkg not in core
        and (m := re.fullmatch(rf"materialization_(\w+?)_(?:default|{adapter})", name))
    }
    # The macros that dbt's seed materialization makes the table with (#6491).
    makes_seed = re.compile(
        rf"(?:(?:default|{adapter})__)?(?:create_csv_table|reset_csv_table|should_full_refresh)"
    )
    for pkg, name, uid in macros_:
        if pkg not in core and makes_seed.fullmatch(name):
            materializations.setdefault("seed", uid)
    tests = {}
    for uid, n in manifest["nodes"].items():
        if n["resource_type"] != "test":
            continue
        meta_ = n.get("test_metadata") or {}
        config = n.get("config") or {}
        kwargs = dict(meta_.get("kwargs") or {})
        kind = None
        if meta_:
            ns = meta_.get("namespace")
            kind = f"{ns}.{meta_['name']}" if ns else meta_["name"]
        depends = list((n.get("depends_on") or {}).get("nodes") or [])
        macros = (n.get("depends_on") or {}).get("macros") or []
        suffix = f".test_{meta_.get('name')}"
        raw_column = kwargs.get("column_name") or n.get("column_name")
        tests[uid] = Test(
            unique_id=uid,
            name=n["name"],
            kind=kind,
            kwargs=kwargs,
            fqn=list(n.get("fqn") or [n["name"]]),
            on=_tested(n, kwargs, depends, relations),
            # dbt's query reads the `column_name` argument; a YAML `column` and an
            # `arguments: {column_name: …}` can differ.
            column=_unquoted(raw_column),
            column_is_expression=_is_expression(raw_column),
            limit=config.get("limit"),
            parent=_parent(kwargs, depends, relations),
            depends_on=depends,
            severity=config.get("severity") or "error",
            where=config.get("where"),
            error_if=config.get("error_if") or "!= 0",
            warn_if=config.get("warn_if") or "!= 0",
            fail_calc=config.get("fail_calc") or "count(*)",
            store_failures=bool(config.get("store_failures"))
            or config.get("store_failures_as") in ("table", "view"),
            dialect=adapter,
            macro=runs_test
            or _dispatched(next((m for m in macros if m.endswith(suffix)), ""), overrides)
            if meta_
            else None,
        )
    return Project(
        root=root,
        name=meta.get("project_name") or root.name,
        relations=relations,
        tests=tests,
        unit_tests=sorted(manifest.get("unit_tests") or {}),
        adapter=adapter,
        dbt_version=meta.get("dbt_version") or "unknown",
        materializations=materializations,
        run_hooks=[
            Hook(uid, when, n["raw_code"])
            for uid, n in manifest["nodes"].items()
            if n["resource_type"] == "operation" and n.get("raw_code")
            for when in ("on-run-start", "on-run-end")
            if when in (n.get("tags") or [])
        ],
        hooks=[
            Hook(uid, when, sql)
            for uid, n in manifest["nodes"].items()
            # An operation is an on-run-start or on-run-end hook. dbt-core 1.12.6
            # runs it in RunTask.safe_run_hooks (dbt/task/run.py), as its own
            # compiled_code (get_hook_sql), and never through a materialization,
            # where a config's hooks run: BuildTask.RUNNER_MAP (dbt/task/build.py)
            # has no runner for it (ruling 437, H3 amended).
            if n["resource_type"] != "operation"
            for when in ("pre-hook", "post-hook")
            for h in (n.get("config") or {}).get(when) or []
            if (sql := (h.get("sql") if isinstance(h, dict) else str(h)) or "").strip()
        ]
        + [
            Hook(uid, f"{language} model", "")
            for uid, n in manifest["nodes"].items()
            if (language := n.get("language") or "sql") != "sql"
        ],
    )


def resolve(text: str, among: list[str], relations: dict[str, Relation]) -> str | None:
    """The relation `ref('x')` or `source('s', 't')` names, among `among`; None where
    several carry that name and nothing tells them apart (two packages, a versioned model)."""
    m = re.search(r"source\(\s*['\"]([^'\"]+)['\"]\s*,\s*['\"]([^'\"]+)['\"]\s*\)", text)
    if m:
        for uid in among:
            r = relations.get(uid)
            if r and r.resource_type == "source" and (r.source_name, r.name) == m.groups():
                return uid
        return None
    m = re.search(
        r"ref\(\s*(?:['\"]([^'\"]+)['\"]\s*,\s*)?['\"]([^'\"]+)['\"]"
        r"(?:\s*,\s*(?:v|version)\s*=\s*['\"]?([\w.]+)['\"]?)?",
        text,
    )
    if m:
        package, name, version = m.groups()
        found = [
            uid
            for uid in among
            if (r := relations.get(uid))
            and r.resource_type != "source"
            and r.name == name
            # The unique id is `model.<package>.<name>[.v<version>]` (Q54).
            and (package is None or uid.split(".")[1] == package)
            and (version is None or str(r.version) == version)
        ]
        # Several relations of that name and nothing to tell them apart: not this one.
        return found[0] if len(found) == 1 else None
    return None


def _parent(kwargs: dict[str, Any], depends: list[str], rels: dict[str, Relation]) -> str | None:
    """The relation a test's parent argument (`to`, `pk_table_name`) names:
    `ref(...)` or `source(...)` alone, not a literal table name or an
    expression that merely contains one."""
    text = kwargs.get("pk_table_name") or kwargs.get("to")
    if isinstance(text, str) and re.fullmatch(r"\s*(?:ref|source)\(.*\)\s*", text, re.S):
        return resolve(text, depends, rels)
    return None


def _tested(
    n: dict[str, Any], kwargs: dict[str, Any], depends: list[str], rels: dict[str, Relation]
) -> str | None:
    if n.get("attached_node"):
        return n["attached_node"]
    model = kwargs.get("model")
    if isinstance(model, str) and (uid := resolve(model, depends, rels)):
        return uid
    return depends[0] if len(depends) == 1 else None


def _file(n: dict[str, Any], install: str, project: str | None) -> str | None:
    """A node's file, relative to the project root. dbt gives the path
    relative to the node's package, which lives in `<install>/<package>/`
    unless it is the project's own (#4528)."""
    path = n.get("original_file_path")
    package = n.get("package_name")
    if not path or not package or package == project:
        return path
    return (Path(install) / package / path).as_posix()


def _install_path(root: Path) -> str:
    import yaml

    try:
        data = yaml.safe_load((root / "dbt_project.yml").read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return "dbt_packages"
    value = data.get("packages-install-path") if isinstance(data, dict) else None
    return value if isinstance(value, str) else "dbt_packages"


def _header(path: Path, config: dict[str, Any]) -> list[str] | None:
    """A seed's columns, as its CSV's first line names them."""
    if not path.is_file():
        return None
    delimiter = config.get("delimiter") or ","
    with path.open(encoding="utf-8-sig", newline="") as f:
        row = next(csv.reader(f, delimiter=delimiter), None)
    return [c.strip() for c in row] if row else None


def _catalog(path: Path) -> dict[str, dict[str, str]]:
    """The column types of each relation in catalog.json, by unique id."""
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    out = {}
    for uid, entry in [*data.get("nodes", {}).items(), *data.get("sources", {}).items()]:
        cols = sorted((entry.get("columns") or {}).values(), key=lambda c: c.get("index", 0))
        out[uid] = {c["name"]: c["type"] for c in cols}
    return out


def _is_expression(raw: Any) -> bool:
    """`raw`, a test's `column_name` argument, is neither a plain identifier
    nor a quoted name: dbt writes it into the SQL as it is."""
    return isinstance(raw, str) and not (
        re.fullmatch(r"[A-Za-z_]\w*", raw)
        or (len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in '"`')
    )


def _unquoted(name: Any) -> Any:
    """A column name unquoted: dbt writes the name of a column with `quote:
    true` in the adapter's quotes, double quotes or backticks, a quote inside
    doubled (#3159)."""
    if isinstance(name, str) and len(name) >= 2 and name[0] == name[-1] and name[0] in '"`':
        return name[1:-1].replace(name[0] * 2, name[0])
    return name
