"""The engine behind a dbt adapter: the SQL a project's models are written
in, the types of their columns, and the semantics they are verified under.

sverify-dbt names no engine of its own. A manifest's adapter
(`metadata.adapter_type`) is the dialect of an installed SQL front-end
(`sverify.engines.EnginePlugin.sql`): DuckDB's and Spark's ship with
sverify, and an engine plugin from outside adds its own the same way. The
plugin gives the dialect the compiled SQL is parsed in, the type names of
the YAML and the catalog, and the semantics a model is verified under, its
engine's own (`semantics="duckdb"`, `"spark"`).

DuckDB runs in process, so a DuckDB project's models are typed by DuckDB
itself, in a scratch database: the contract compares with what DuckDB gives,
and a source dbt-duckdb reads from files takes the files' types. Every other
engine's models are typed by its front-end's lift, whose schema is what the
engine gives for the SQL as the front-end reads it.
"""

from __future__ import annotations

import functools
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

import duckdb
import ibis
import sqlglot as sg
import sverify as sv
from sqlglot.dialects.dialect import Dialect, NormalizationStrategy
from sverify.engines import EnginePlugin, dialect_tables, plugins
from sverify.errors import UnsupportedError

from sverify_dbt.manifest import ProjectError

if TYPE_CHECKING:
    from pathlib import Path

    from sverify_dbt.manifest import Relation

#: The dialect of the SQL conditions `sv.verify` reads (`requires`,
#: `ensures`): DuckDB's, whatever the transformation's.
CONDITIONS = "duckdb"

#: The SQL that gives the run's start as a constant, with the values dbt renders
#: `run_started_at` and its date to. A hint names the first time and the first date
#: that the adapter's front-end reads (`Engine.clock_hint`, rulings 385 and 632).
RUN_STARTED = {
    "{{ run_started_at }}": "2026-01-02 03:04:05.678901+00:00",
    "{{ run_started_at.date() }}": "2026-01-02",
}
RUN_TIMES = ("'{{ run_started_at }}'::timestamptz", "TIMESTAMP '{{ run_started_at }}'")
RUN_DATES = ("'{{ run_started_at.date() }}'::date",)


def plugin(adapter: str) -> EnginePlugin:
    """The installed engine plugin whose SQL front-end reads `adapter`'s SQL.

    Raises:
        ProjectError: No installed plugin reads it; the message names the
            adapters one reads.
    """
    found = {p.sql.read: p for p in plugins().values() if p.sql is not None}
    if adapter not in found:
        raise ProjectError(
            f"the project uses the {adapter} adapter, and no installed sverify profile reads its "
            f"SQL; sverify-dbt reads the adapters {', '.join(sorted(found))}, and a profile "
            "plugin adds others (#2450)"
        )
    return found[adapter]


#: A setting in `SQLFrontEnd.assumes`, with its assumed value: `spark.sql.ansi.enabled=true`,
#: `DEFAULT_DDL_COLLATION`.
_SETTING = re.compile(r"\b([A-Za-z][A-Za-z0-9]*(?:[._][A-Za-z0-9]+)+)(?:=([^\s,)]+))?")

_COMMENT = re.compile(r"--[^\n]*|/\*.*?\*/", re.DOTALL)
#: `RESET` without a name: every setting is back at the session's default.
_RESET = re.compile(r"(?:^|;)\s*RESET\s*(?:;|$)", re.IGNORECASE)
#: The SQL standard's statement for the session's time zone, with the zone if it is a text.
_TIME_ZONE = re.compile(r"\bSET\s+TIME\s+ZONE\b(?:\s+['\"]([^'\"]*)['\"])?", re.IGNORECASE)


#: The collation in a column's type, `VARCHAR COLLATE NOCASE`.
_COLLATE = re.compile(r"\bCOLLATE\s+['\"]?([\w.-]+)", re.IGNORECASE)
#: Those that compare text by its code points, as a proof does.
_BINARY = {"binary", "c", "posix", "utf8_binary"}


def _collated(types: dict[str, Any]) -> str | None:
    """Why no proof holds of a table with columns of `types`: one is declared with a
    collation, such as `NOCASE`, under which other texts are equal (#6984)."""
    for c, t in types.items():
        for name in _COLLATE.findall(str(t)):
            if name.lower() not in _BINARY:
                return (
                    f"the column {c} has the collation {name}, and a proof compares text by its "
                    "code points"
                )
    return None


@dataclass(frozen=True)
class ContractType:
    """A contract's type beside the type of the model's column."""

    met: bool | None
    """The column meets the declared type; None where sverify can't tell."""
    changes: bool = False
    """dbt builds the table all the same, and its column may hold other values than the
    SELECT's: the engine converts them to the declared type."""


class Unplannable(Exception):
    """The engine cannot plan a model's compiled SQL; the message says why."""


class Engine:
    """How sverify-dbt reads a project's models for one adapter: the input
    tables it knows, by name, and each model's output types."""

    creates_contract = False
    """dbt creates a table that has an enforced contract with the declared column types, or
    fails the build. False where no dbt run has shown it, as on Spark."""

    contract_stops_null: frozenset[str] = frozenset()
    """The constraints of an enforced contract with which a dbt run failed the build of a table
    on a NULL. None where no run has shown it, nor on Spark, where dbt builds a Parquet table
    with the NULL (dbt-spark 1.11.1, #6490)."""

    recreates_seeds = False
    """dbt creates the table of a seed with `full_refresh: true` anew in each build, with the
    types of its `column_types`. False where no dbt run has shown it, as on Spark and
    Snowflake."""

    def reads_files(self, r: Relation) -> bool:
        """Whether the source `r` is, or may be, no table of the database: dbt writes a path
        in place of the table, as in Spark's ``delta.`/data/t` ``."""
        return "/" in (r.relation_name or "")

    def writes_files(self, r: Relation) -> bool:
        """Whether the seed, model or snapshot `r` writes, or may write, files that a source
        can read: any whose rows dbt stores, where the adapter can't say more."""
        return (r.materialized or "view") not in ("view", "ephemeral")

    OTHER_NAMES: Mapping[str, str] = MappingProxyType({})
    """The other names of the settings in `assumes`, with the one it has."""

    def __init__(self, plugin: EnginePlugin):
        assert plugin.sql is not None
        self.title = plugin.title or plugin.engine
        self.dialect = plugin.sql.read
        self.semantics = plugin.engine
        self.types = plugin.sql.types
        self.assumes = plugin.sql.assumes
        strategy = Dialect.get_or_raise(self.dialect).normalization_strategy
        self.upper = strategy is NormalizationStrategy.UPPERCASE
        """The engine keeps an unquoted name in upper case, as Snowflake does."""
        self._lift = plugin.sql.lift

    @functools.cached_property
    def clock_hint(self) -> str:
        """What a refusal of a clock function (`CURRENT_TIME`, `TRANSACTION_TIMESTAMP()`)
        says to do instead, in dbt's terms: dbt renders the run's start, or a var, as a
        constant. Only forms this adapter's front-end reads are named."""
        time = next(filter(self._constant, RUN_TIMES), None)
        date = next(filter(self._constant, RUN_DATES), None)
        forms = [f"`{time}` (the run's start, in UTC)"] if time else []
        if date:
            forms.append(f"`{date}` ({'its date' if time else 'the date the run started, in UTC'})")
        written = f"write {', '.join(forms)} or a" if forms else "write a"
        return f"{written} `{{{{ var() }}}}`, which dbt compiles to a constant"

    def _constant(self, form: str) -> bool:
        """Whether the front-end reads `form` as dbt renders it."""
        for jinja, value in RUN_STARTED.items():
            form = form.replace(jinja, value)
        try:
            self._lift(f"SELECT {form} AS {self.name('x')}", {}, self.semantics)
        except UnsupportedError:
            return False
        return True

    def name(self, name: str, *, quoted: bool = False) -> str:
        """The name the engine gives a table or column the project calls `name`."""
        return name.upper() if self.upper and not quoted else name

    def _reads(self, t: str) -> Any:
        """`t` as the front-end reads the type of a column; None for a name it
        doesn't have, or a type whose values it doesn't read."""
        try:
            got = self.types.from_string(t)
        except Exception:  # noqa: BLE001 - SQLGlot and Ibis raise several kinds
            return None
        return None if got.is_binary() or got.is_unknown() else got

    def ddl_type(self, t: str) -> Any:
        """The type of the column a table declared with `t` gets, where a number
        without precision and scale has the engine's default ones; None as for
        `_reads`."""
        try:
            full = sg.exp.DataType.build(t, dialect=self.dialect).sql(self.dialect)
        except (sg.errors.SqlglotError, ValueError):
            return self._reads(t)
        return self._reads(t) or self._reads(full)

    def incomplete(self, t: str) -> bool:
        """Whether `t`, a type a catalog or a YAML gives, leaves out what sverify needs:
        `NUMBER` alone, which Snowflake's catalog shows for a number of any precision
        and scale."""
        return self._reads(t) is None and self.ddl_type(t) is not None

    def complete(self, t: str, declared: str | None) -> str:
        """The catalog's type `t`, or `declared`, the YAML's, where `t` is `incomplete` and
        `declared` is a complete type of its kind."""
        if declared is None or not self.incomplete(t):
            return t
        full, default = self._reads(declared), self.ddl_type(t)
        return declared if full is not None and type(full) is type(default) else t

    def precision(self, t: str) -> int | None:
        """The digits after the second that `t` states of a timestamp without a time zone,
        on an engine whose catalog leaves them out (`_omits_precision`); None for another
        type, and for `TIMESTAMP_NTZ` alone."""
        if not getattr(self.types, "_omits_precision", False) or "(" not in t:
            return None
        got = self._reads(t)
        return got.scale if got is not None and got.is_timestamp() else None

    def listed_bare(self, t: str) -> bool:
        """Whether `t` is a timestamp without a time zone listed without its precision."""
        got = self._reads(t) if getattr(self.types, "_omits_precision", False) else None
        return got is not None and got.is_timestamp() and "(" not in t

    def changed_settings(self, sql: str) -> list[str]:
        """The settings the front-end assumes (`SQLFrontEnd.assumes`) that `sql`, a
        hook, names, but for one it sets to the assumed value. `SET TIME ZONE` names
        the session's time zone, and `RESET` alone every setting."""
        text = _COMMENT.sub(" ", sql)
        everything = _RESET.search(text) is not None
        for other, name in self.OTHER_NAMES.items():
            sql = re.sub(rf"(?<![\w.]){other}(?![\w.])", name, sql, flags=re.IGNORECASE)
        zones = [m[1] for m in _TIME_ZONE.finditer(text)]
        out = []
        for name, value in _SETTING.findall(self.assumes):
            sets = re.compile(rf"(?<![\w.]){re.escape(name)}(?![\w.])(?:\s*=\s*'?([\w.]+))?", re.I)
            values = [m[1] for m in sets.finditer(sql)]
            if name.lower().endswith("timezone"):
                values += zones
            if everything or any(
                not value or v is None or v.lower() != value.lower() for v in values
            ):
                out.append(name)
        return out

    def contract_type(self, declared: str, sql: str, column: str, t: str) -> ContractType:
        """How `declared`, a contract's type, stands to `t`, the type of `column` in the
        result of the model's `sql`, as `plan` gave it: dbt builds no table where the two
        differ."""
        return ContractType(self.type_name(declared) == self.type_name(t))

    def refuses(self, condition: Any, columns: dict[str, str]) -> str | None:
        """Why the engine may read `condition`, on a row of a table with `columns`, in
        another way than sverify does; None where it reads it alike. sverify reads a
        condition as DuckDB."""
        return None

    def create(self, name: str, types: dict[str, Any], failure: str) -> str | None:
        """Make `name` an input table of these column types; None when
        done, else why it cannot be, after `failure`."""
        raise NotImplementedError

    def file_types(self, r: Relation, root: Path) -> tuple[dict[str, str] | None, str | None]:
        """The column types of a source read from files, or why there are none."""
        return None, None

    def plan(self, sql: str, inputs: list[str]) -> dict[str, str]:
        """The output column types of `sql` over the tables `inputs`.

        Raises:
            Unplannable: The engine cannot plan it.
            sverify.errors.UnsupportedError: sverify cannot read it.
        """
        raise NotImplementedError

    def built(
        self, sql: str, types: dict[str, str], declared: dict[str, str | None] | None = None
    ) -> dict[str, Any]:
        """The column types of the table a model's `sql` builds, for the models
        that read it (`create`): `types`, the ones `plan` gave, in its order.
        `declared` has the types of an enforced contract dbt creates the table with."""
        return types

    def columns(self, name: str) -> dict[str, str]:
        """The column types of the input table `name`."""
        raise NotImplementedError

    def verify(self, sql: str, tables: dict[str, dict[str, str]], **kw: Any) -> Any:
        """`sv.verify` of a model's SQL, planned before, over `tables`."""
        raise NotImplementedError

    def ibis_tables(self, names: list[str]) -> dict[str, ibis.Table]:
        """The input tables `names`, typed as the SQL front-end reads them."""
        return dict(dialect_tables(self.dialect, {n: self.columns(n) for n in names}))

    def read(self, sql: str, tables: Mapping[str, ibis.Table]) -> ibis.Table:
        """`sql` over `tables` as the SQL front-end reads it."""
        return sv.sql(sql, dialect=self.dialect, semantics=self.semantics, tables=tables)

    def type_name(self, t: str) -> str:
        """The engine's own name of the type `t`, as declared."""
        raise NotImplementedError

    def proved_name(self, t: Any) -> str:
        """The engine's own name of the Ibis type `t` of a proved output."""
        raise NotImplementedError


def _limits() -> dict[str, str]:
    """DuckDB's settings for the memory budget, as sverify's own connections
    take it (`SVERIFY_MEMORY_LIMIT`, `--memory-limit`): the limit, and where
    to spill past it where `SVERIFY_TEMP_DIRECTORY` says (#4270)."""
    limit = os.environ.get("SVERIFY_MEMORY_LIMIT", "").strip()
    if not limit:
        return {}
    spill = os.environ.get("SVERIFY_TEMP_DIRECTORY")
    return {"memory_limit": limit, **({"temp_directory": spill} if spill else {})}


class DuckDBEngine(Engine):
    """DuckDB in process: a scratch database of empty tables, under the
    memory budget. Running out of memory is the budget's error, never a
    model DuckDB cannot read."""

    creates_contract = True
    contract_stops_null = frozenset({"not_null", "primary_key"})
    recreates_seeds = True

    ASSUMES = (
        "default_null_order=nulls_last, default_order=ascending, integer_division=false, "
        "error_on_division_by_zero=true, ieee_floating_point_ops=true, "
        "default_collation=binary, scalar_subquery_error_on_multiple_rows=true"
    )
    """The settings of the profile that change what a query gives, at their defaults. The
    binary collation is the default one by name."""

    OTHER_NAMES = MappingProxyType({"null_order": "default_null_order"})

    def reads_files(self, r: Relation) -> bool:
        return r.external or r.plugin

    def writes_files(self, r: Relation) -> bool:
        """The other materializations of dbt-duckdb write to the database alone; one it
        doesn't have may do anything."""
        return r.is_model and (r.materialized or "view") not in (
            *("table", "view", "incremental", "ephemeral", "table_function"),
        )

    def __init__(self, plugin: EnginePlugin):
        super().__init__(plugin)
        self.assumes = self.ASSUMES
        self.con = duckdb.connect(config={**_limits()})
        self.described: dict[str, dict[str, str]] = {}

    def create(self, name: str, types: dict[str, Any], failure: str) -> str | None:
        if why := _collated(types):
            return f"{failure}: {why}"
        cols = ", ".join(f"{_q(c)} {t}" for c, t in types.items())
        try:
            self.con.execute(f"CREATE TABLE {_q(name)} ({cols})")
        except duckdb.OutOfMemoryException:
            raise
        except duckdb.Error as e:
            return f"{failure}: {first_line(e)}"
        return None

    def file_types(self, r: Relation, root: Path) -> tuple[dict[str, str] | None, str | None]:
        """As DuckDB reads the files, paths taken from the project's
        directory as dbt runs it (#3171). A URL is never opened."""
        path = r.relation_name or ""
        if "://" in path:
            return None, (
                f"{r.ref} is read from {path}, a URL sverify-dbt does not open: give each of "
                "its columns a data_type in its YAML"
            )
        # No extension loads, so no URL scheme (httpfs, S3) can be read.
        con = duckdb.connect(
            config={
                "autoload_known_extensions": False,
                "autoinstall_known_extensions": False,
                **_limits(),
            }
        )
        try:
            con.execute("SET file_search_path = ?", [str(root)])
            rows = con.execute(f"DESCRIBE SELECT * FROM {path}").fetchall()
        except duckdb.OutOfMemoryException:
            raise
        except duckdb.Error as e:
            return None, (
                f"{r.ref} is read from {path}, whose columns DuckDB cannot read: "
                f"{first_line(e)}; give each of its columns a data_type in its YAML"
            )
        finally:
            con.close()
        return {row[0]: row[1] for row in rows}, None

    def plan(self, sql: str, inputs: list[str]) -> dict[str, str]:
        try:
            out = self.con.execute(f"DESCRIBE {sql}").fetchall()
        except duckdb.OutOfMemoryException:
            raise
        except duckdb.Error as e:
            raise Unplannable(f"DuckDB cannot plan the compiled SQL: {first_line(e)}") from e
        return {row[0]: row[1] for row in out}

    def columns(self, name: str) -> dict[str, str]:
        """As DuckDB describes the table, once: every model that reads it asks."""
        if name not in self.described:
            rows = self.con.execute(f"DESCRIBE SELECT * FROM {_q(name)}").fetchall()
            self.described[name] = {row[0]: row[1] for row in rows}
        return dict(self.described[name])

    def verify(self, sql: str, tables: dict[str, dict[str, str]], **kw: Any) -> Any:
        # sverify reads DuckDB's type names (`verify(tables=...)`).
        return sv.verify(sql, tables=tables, semantics=self.semantics, **kw)

    def type_name(self, t: str) -> str:
        """`int` is INTEGER, `text` VARCHAR."""
        try:
            row = self.con.execute(f"SELECT typeof(CAST(NULL AS {t}))").fetchone()
            return str(row[0]) if row else t.upper()
        except duckdb.OutOfMemoryException:
            raise
        except duckdb.Error:
            return t.upper()

    def proved_name(self, t: Any) -> str:
        return self.type_name(self.types.to_string(t))


class LiftedEngine(Engine):
    """An engine typed by its SQL front-end's lift: no engine runs."""

    def __init__(self, plugin: EnginePlugin):
        super().__init__(plugin)
        self.tables: dict[str, ibis.Table] = {}
        assert plugin.sql is not None
        self.lift = plugin.sql.lift
        self.lifted: dict[str, Any] = {}
        """Each model's SQL, lifted, by its text."""
        self.casts_contract = getattr(self.types, "_casts_contract", False)
        """dbt compares a contract's column with the model's by the kind of its type alone,
        and the engine converts the values to the declared type, as the engine's package
        states of its column types (`_casts_contract`)."""
        self.creates_contract = self.casts_contract
        self.contract_stops_null = getattr(self.types, "_contract_stops_null", frozenset())

    def create(self, name: str, types: dict[str, Any], failure: str) -> str | None:
        if name in self.tables:  # as DuckDB refuses a second CREATE TABLE
            return f"{failure}: another input is already named {name}"
        if why := _collated(types):
            return f"{failure}: {why}"
        try:
            self.tables |= dialect_tables(self.dialect, {name: types})
        except ValueError as e:
            return f"{failure}: {first_line(e)}"
        return None

    def ibis_tables(self, names: list[str]) -> dict[str, ibis.Table]:
        return {n: self.tables[n] for n in names}

    def plan(self, sql: str, inputs: list[str]) -> dict[str, str]:
        tables = self.ibis_tables(inputs)
        if self.upper:
            self._check_names(sql, tables)
        expr = self.read(sql, tables)
        self.lifted[sql] = expr
        return {c: self.types.to_string(t) for c, t in expr.schema().items()}

    def _check_names(self, sql: str, tables: dict[str, ibis.Table]) -> None:
        """Refuse a name that matches an input's column only in another case: `"id"` and
        `ID` are two names to the engine, and the front-end takes a table's `id` for either."""
        written = {
            self.name(i.name, quoted=i.quoted)
            for i in sg.parse_one(sql, read=self.dialect).find_all(sg.exp.Identifier)
        }
        folded = {n.upper(): n for n in written}
        for table, t in tables.items():
            for c in t.columns:
                if c not in written and (other := folded.get(c.upper())) is not None:
                    raise Unplannable(
                        f"it has the name {other}, and {table} has the column {c}: "
                        f"{self.title} keeps the two apart. If they are one column, state its "
                        "name in the YAML as the table has it, with `quote: true` where it "
                        "isn't in upper case, or run `dbt docs generate`"
                    )

    def built(
        self, sql: str, types: dict[str, str], declared: dict[str, str | None] | None = None
    ) -> dict[str, Any]:
        """The lift's own types, not their names read back; or the contract's, where the
        engine converts the values to them (`casts_contract`)."""
        lifted = self.lifted[sql].schema()
        out = {c: lifted[c].copy(nullable=True) for c in types}
        for c, t in (declared or {}).items() if self.casts_contract else ():
            if c in out and t is not None:
                out[c] = self.ddl_type(t) or t
        return out

    def contract_type(self, declared: str, sql: str, column: str, t: str) -> ContractType:
        if not self.casts_contract:
            return super().contract_type(declared, sql, column, t)
        want, got = self.ddl_type(declared), self.lifted[sql].schema()[column]
        if want is None or got.is_binary():
            return ContractType(None, changes=True)
        want, got = want.copy(nullable=True), got.copy(nullable=True)
        numbers = _is_number(want) and _is_number(got)
        kind = numbers or type(want) is type(got)
        return ContractType(want == got or (None if kind else False), changes=want != got)

    def refuses(self, condition: Any, columns: dict[str, str]) -> str | None:
        """The front-end's own refusal of `condition`, written in the engine's SQL: a text
        beside a number, for one, which engines convert differently. None for a text that
        does not parse: sverify says so where it reads the condition (`_Checker._verify`)."""
        if not isinstance(condition, str):
            return None
        try:
            tree = sg.parse_one(condition, read=CONDITIONS)
        except sg.errors.SqlglotError:
            return None
        is_ = tree.this if isinstance(tree, sg.exp.Not) else None
        if (
            isinstance(is_, sg.exp.Is)
            and isinstance(is_.this, sg.exp.Column)
            and isinstance(is_.expression, sg.exp.Null)
        ):
            return None  # `IS NOT NULL` reads no value
        names = {c.lower(): c for c in columns}
        for col in tree.find_all(sg.exp.Column):
            name = names.get(col.name.lower(), col.name)
            col.set("this", sg.exp.to_identifier(name, quoted=True))
        table = self.name("sverify_rows")
        sql = f"SELECT {tree.sql(self.dialect)} AS {self.name('holds')} FROM {table}"
        [rows] = dialect_tables(self.dialect, {table: columns}).values()
        try:
            self.lift(sql, {table: rows.schema()}, self.semantics)
        except UnsupportedError as e:
            return " ".join(e.why.split())
        return None

    def columns(self, name: str) -> dict[str, str]:
        return {c: self.types.to_string(t) for c, t in self.tables[name].schema().items()}

    def verify(self, sql: str, tables: dict[str, dict[str, str]], **kw: Any) -> Any:
        return sv.verify(self.lifted[sql], semantics=self.semantics, **kw)

    def type_name(self, t: str) -> str:
        try:
            [dtype] = dialect_tables(self.dialect, {"t": {"c": t}})["t"].schema().values()
        except ValueError:
            return t.upper()
        return self.types.to_string(dtype)

    def proved_name(self, t: Any) -> str:
        return self.types.to_string(t)


def _is_number(t: Any) -> bool:
    return t.is_decimal() or t.is_integer()


def engine(adapter: str) -> Engine:
    """The engine for `adapter`'s projects.

    Raises:
        ProjectError: No installed engine plugin reads its SQL.
    """
    p = plugin(adapter)
    return DuckDBEngine(p) if p.sql and p.sql.read == "duckdb" else LiftedEngine(p)


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def first_line(e: BaseException) -> str:
    lines = str(e).strip().splitlines()
    return lines[0] if lines else type(e).__name__
